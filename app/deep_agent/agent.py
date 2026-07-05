"""Deep Agent 工厂 - create_nl2sql_agent() 函数。

基于 `deepagents.create_deep_agent` 创建 NL2SQL Agent 实例。
组装所有 Tool 和 Sub-Agent，配置 System Prompt 和中断策略。

核心架构（双模型）：
- 主 Agent：DeepSeek-V4-Pro（关键推理/决策） + 5 个 Tool + 3 个 Sub-Agent
- Sub-Agent：DeepSeek-V4-Flash（轻量任务：召回/生成）
- 三路并行（extract_keywords + 2 个召回 Sub-Agent）+ 1 路 SQL 生成 Sub-Agent
- search_values 作为主 Agent 直接工具（不通过 Sub-Agent），一次查询一次 ES 请求
- 长期记忆已启用完整模式：MinIO 按天分文件保存 + 加载（AGENTS-YYYY-MM-DD.md）
- execute_sql 执行前通过 deepagents HumanInTheLoopMiddleware 中断，由 QueryService 检测并恢复
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone, timedelta
from typing import Optional

import numpy as np
from deepagents import create_deep_agent
from deepagents.backends.composite import CompositeBackend
from deepagents.backends.state import StateBackend
from langchain.agents.middleware.types import AgentMiddleware, ModelRequest
from langchain_core.messages import SystemMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver

from app.clients.ai_clients import AIClients
from app.clients.embedding_client_manager import embedding_manager
from app.clients.mysql_client_manager import mysql_client_manager_meta
from app.conf.app_config import app_config as _app_config
from app.core.log import logger
from app.deep_agent.backends import MinIOBackend
from app.deep_agent.config import DeepAgentConfig
from app.deep_agent.prompts import get_system_prompt
from app.repositories.mysql.chat_mysql_repository import ChatMysqlRepository

# ── L2 用户查询传递（中间件通过模块变量获取）────────────────────
_l2_user_query: Optional[str] = None


def set_l2_user_query(query: str) -> None:
    """设置当前查询文本，供 SqlGeneratorLimitMiddleware 的 L2 匹配使用。"""
    global _l2_user_query
    _l2_user_query = query
from app.deep_agent.sub_agents import (
    column_recaller_def,
    metric_recaller_def,
    sql_generator_def,
)
from app.deep_agent.tools import (
    extract_keywords_tool,
    search_values_tool,
    get_table_schema_tool,
    get_db_context_tool,
    get_sql_by_task_id_tool,
    execute_sql_tool,
)

# ── MinIO 记忆后端（模块级单例）───────────────────────────────────────
# 延迟初始化，首次调用 create_nl2sql_agent 时创建，之后所有 Agent 和
# query_router 共享同一连接。

_minio_memory_backend: Optional[MinIOBackend] = None


def _today_str() -> str:
    """返回今日日期字符串（北京时间 UTC+8）。"""
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d")


def _today_memory_path() -> str:
    """返回今日记忆文件路径。"""
    return f"/memories/AGENTS-{_today_str()}.md"


def get_minio_memory_backend() -> Optional[MinIOBackend]:
    """获取 MinIO 记忆后端（模块级单例）。"""
    return _minio_memory_backend


def append_memory_entry(user_query: str, task_id: str) -> bool:
    """将一次查询记录追加到 MinIO 今日记忆文件。

    按天分文件存储：每天一个 /memories/AGENTS-YYYY-MM-DD.md。
    只保存 user_query → task_id 映射，不存完整 SQL。
    LLM 通过 get_sql_by_task_id_tool 按需获取 SQL。

    在 query_router 保存完对话后调用，100% 可靠，不依赖 Agent 行为。

    Args:
        user_query: 用户原始问题
        task_id: 查询任务 ID（chat_message 表中的主键）

    Returns:
        True 如果写入成功
    """
    global _minio_memory_backend
    if _minio_memory_backend is None:
        logger.warning("MinIO 记忆后端未初始化，跳过记忆写入")
        return False

    file_path = _today_memory_path()

    # 确保今日文件存在（首次写入时创建）
    _ensure_memory_file(_minio_memory_backend, file_path)

    # 用户问题中如有 | 也转义
    query_safe = user_query.replace("|", "\\|")

    edit_result = _minio_memory_backend.edit(
        file_path=file_path,
        old_string="<!-- MEMORY_APPEND_POINT -->",
        new_string=(
            f"| {query_safe} | {task_id} |\n"
            "<!-- MEMORY_APPEND_POINT -->"
        ),
    )

    if edit_result.error:
        logger.warning("写入记忆失败: {}", edit_result.error)
        return False

    logger.info("记忆写入成功: {} → {}", user_query[:30], task_id)
    return True


# ── NL2SQL 记忆规则覆盖中间件 ──────────────────────────────────────────
# MemoryMiddleware 注入的 <memory_guidelines> 包含"不为 one-time task 保存"
# 的规则，而 NL2SQL 每次查询的 SQL/字段选择对后续查询有价值，必须覆盖此规则。


class Nl2sqlMemoryOverrideMiddleware(AgentMiddleware):
    """在 MemoryMiddleware 之后运行，将 <memory_guidelines> 中的
    'one-time task' 禁止规则替换为 NL2SQL 专用版本。

    使用 `wrap_model_call` 钩子（非 `modify_request`，因为 `modify_request`
    不是 AgentMiddleware 的标准接口，框架不会自动调用）。
    """

    def _process(self, request: ModelRequest) -> ModelRequest:
        if request.system_message is None:
            logger.info("Nl2sqlMemoryOverrideMiddleware: system_message 为空，跳过")
            return request

        text = request.system_message.text

        # 确认 agent_memory 是否被 MemoryMiddleware 注入
        has_agent_memory = "<agent_memory>" in text
        has_l2_section = "历史查询复用" in text
        mem_start = text.find("<agent_memory>")
        mem_end = text.find("</agent_memory>")
        mem_len = mem_end - mem_start if mem_start >= 0 and mem_end >= 0 else 0
        logger.info(
            "Nl2sqlMemoryOverrideMiddleware: has_agent_memory={}, has_L2_section={}, agent_memory_len={}, total_len={}",
            has_agent_memory, has_l2_section, mem_len, len(text),
        )

        # 要替换的原文（来自 deepagents MemoryMiddleware MEMORY_SYSTEM_PROMPT）
        old_line = (
            "    - When the information is a one-time task request "
            '(e.g., "Find me a recipe", "What\'s 25 * 4?")'
        )
        new_line = (
            "    - When the information is a temporary, trivial task "
            '(e.g., "What day is it?", "Hello", one-off lookups). '
            "**NL2SQL queries are NOT one-time tasks** — "
            "every query's SQL patterns, field choices, and JOIN logic "
            "are valuable future context and MUST be saved to `/memories/AGENTS-YYYY-MM-DD.md` "
            "(today's daily memory file)."
        )

        if old_line not in text:
            return request

        text = text.replace(old_line, new_line)
        new_msg = SystemMessage(content=text)
        return request.override(system_message=new_msg)

    def wrap_model_call(self, request, handler):
        return handler(self._process(request))

    async def awrap_model_call(self, request, handler):
        return await handler(self._process(request))


class SqlGeneratorLimitMiddleware(AgentMiddleware):
    """限制 sql-generator 最多 2 次 + 首次调用前做 L2 向量化匹配。

    System Prompt 已明确「sql-generator 最多 2 次，绝不可调用第 3 次」，
    但 LLM（DeepSeek-V4-Pro）偶尔会违规。此中间件通过 wrap_tool_call 钩子
    在工具调用层面前置拦截，第 3 次调用直接返回 ToolMessage 阻止执行。

    L2 匹配：第 1 次 sql-generator 调用前，用 BAAI Embedding 向量化
    比对当前查询与 MinIO AGENTS-*.md 中的历史查询。命中（cosine >= 阈值）
    则自动注入 【历史参考】 到 task description。
    """

    def __init__(self, l2_threshold: float = 0.75):
        super().__init__()
        self._count = 0           # sql-generator 调用次数
        self._l2_done = False     # L2 匹配已完成标记
        self._l2_threshold = l2_threshold  # L2 cosine 匹配阈值

    # ── L2 向量化匹配 ──────────────────────────────────────────

    async def _do_l2_match(self, request) -> str | None:
        """L2 向量化语义匹配：用 BAAI Embedding 比对当前查询与历史查询。

        整体流程（6 步）：
          1. 防重复：_l2_done 标记保证每轮查询只执行一次
          2. 读 MinIO 今日记忆文件（AGENTS-YYYY-MM-DD.md）
          3. 正则解析出 {历史查询文本 → task_id} 映射
          4. BAAI Embedding 向量化当前查询 + 全部历史查询 → 批量 cosine 相似度
          5. 最高相似度 >= 阈值 0.75 → 命中；否则返回 None
          6. 命中后通过 task_id 反查 MySQL chat_message 表 → 返回完整 SQL

        设计考量：
          - 阈值设为 0.75：经实测调整，平衡召回率和精准度
            错误的"参考"比没有参考更危险
          - 只读今日文件：避免跨天记忆膨胀带来的匹配噪音和性能开销
          - 批量向量化：all_texts 一次性发给 embedding 服务，减少网络往返次数
          - 解耦存储：MinIO 只存轻量的 query→task_id 映射，完整 SQL 在 MySQL 中按需查询
          - 1e-10 防止除零：当历史查询数量为 1 且向量碰巧为零向量时的边界保护

        Args:
            request: 工具调用请求（实际未使用，通过模块变量 _l2_user_query 获取查询文本）

        Returns:
            命中时返回历史参考 SQL 文本（将被注入 sql-generator 的 task description），
            未命中或任何环节失败返回 None
        """
        # ── 步骤 1：防重复执行 ──
        # _l2_done 标记保证整轮 Agent 生命周期内只匹配一次，
        # 避免每次 sql-generator 调用都重复读 MinIO / 算 embedding
        if self._l2_done:
            return None
        self._l2_done = True

        # ── 步骤 2：获取当前查询文本 ──
        # _l2_user_query 是模块级全局变量，由 query_router 在查询开始时
        # 通过 set_l2_user_query() 设置。中间件不直接持有 request 中的 query
        user_query = _l2_user_query
        if not user_query:
            return None

        # ── 步骤 3：读 MinIO 今日记忆文件 ──
        # MinIO Backend 是模块级单例，若未初始化则静默跳过
        if _minio_memory_backend is None:
            return None

        # 北京时间（UTC+8），与记忆文件命名规则保持一致
        today = datetime.now(timezone.utc) + timedelta(hours=8)
        memory_file = f"/memories/AGENTS-{today.strftime('%Y-%m-%d')}.md"

        try:
            raw_content = _minio_memory_backend.read(memory_file)
        except Exception:
            return None

        # MinIOBackend.read() 在文件不存在时返回以 "Error" 开头的字符串
        if raw_content.startswith("Error"):
            return None

        # ── 步骤 4：正则解析记忆文件 → {历史查询文本: task_id} ──
        # 记忆文件格式示例：
        #   | 上月华东区GMV是多少   | task_a1b2c3d4 |
        #   | 本周新增客户数统计     | task_e5f6g7h8 |
        # 正则分组：group(1)=问题文本  group(2)=task_id（十六进制格式）
        entries: dict[str, str] = {}
        for line in raw_content.split("\n"):
            m = re.match(r"\|\s*(.+?)\s*\|\s*(task_[a-f0-9]+)\s*\|", line.strip())
            if m:
                # 入口处 append_memory_entry() 已对管道符做了转义（\|），
                # 但 MinIO 存储的是原始转义形式，这里读回来时 | 已被还原
                entries[m.group(1).strip()] = m.group(2).strip()

        if not entries:
            return None

        # 历史查询文本列表，保持与 entries 相同顺序
        hist_queries = list(entries.keys())

        # ── 步骤 5：BAAI Embedding 向量化 + 批量 cosine 相似度计算 ──
        try:
            # 5a. 批量向量化：当前查询排在第一位，历史查询从第二位开始
            #     一次网络请求拿到所有 embedding，避免 N+1 问题
            all_texts = [user_query.strip()] + hist_queries
            embeddings = await embedding_manager.batch_vectorization(all_texts)

            # 5b. 分离当前查询向量和历史查询向量
            query_vec = np.array(embeddings[0])        # shape: (embedding_size,)
            hist_vecs = np.array(embeddings[1:])       # shape: (n_hist, embedding_size)

            # 5c. 批量 cosine 相似度：cos(a,b) = (a·b) / (|a| × |b|)
            query_norm = np.linalg.norm(query_vec)     # 当前查询向量的 L2 范数（标量）
            hist_norms = np.linalg.norm(hist_vecs, axis=1)  # 每个历史向量的 L2 范数（向量）
            # 点积 + 逐元素除法 → 每个历史查询与当前查询的 cosine 相似度
            # +1e-10 防止当某历史向量碰巧为零向量时产生除零错误
            cosine_sims = np.dot(hist_vecs, query_vec) / (hist_norms * query_norm + 1e-10)

            # 5d. 取相似度最高的那条历史查询
            best_idx = int(np.argmax(cosine_sims))
            best_score = float(cosine_sims[best_idx])
            best_query = hist_queries[best_idx]         # 匹配到的历史查询文本
            best_task_id = entries[best_query]           # 对应的 task_id

            # 5e. 阈值判断：低于阈值直接返回 None，不做任何注入（宁缺毋滥）
            if best_score < self._l2_threshold:
                logger.info(
                    "L2 向量匹配: 未命中 (cosine={:.3f}, 阈值={:.0%}), 候选=\"{}\"",
                    best_score, self._l2_threshold, best_query,
                )
                return None

            # ── 步骤 6：从 MySQL 反查完整 SQL ──
            # MinIO 记忆文件只存 query→task_id 映射（省空间），
            # 完整 SQL 存储在 MySQL meta 库 chat_message 表中

            # 延迟初始化 MySQL 连接（首次使用时才建连）
            if mysql_client_manager_meta.session_factory is None:
                mysql_client_manager_meta.init()
            async with mysql_client_manager_meta.session_factory() as session:
                repo = ChatMysqlRepository(session)
                msg = await repo.get_by_task_id(best_task_id)

            # 防御：历史记录可能已被删除或 SQL 字段为空
            if msg is None or not msg.sql_text:
                logger.warning("L2 向量匹配: task_id={} 的 SQL 为空", best_task_id)
                return None

            logger.info(
                "L2 向量匹配命中: cosine={:.3f}, \"{}\" → task_id={}, SQL长度={}",
                best_score, best_query, best_task_id, len(msg.sql_text),
            )
            return msg.sql_text

        except Exception as e:
            # L2 匹配是锦上添花的功能，任何异常都不应中断主流程
            # 匹配失败静默降级为无参考模式，Agent 正常生成 SQL
            logger.warning("L2 向量匹配失败: {}", e)
            return None

    # ── sql-generator 调用拦截 ──────────────────────────────────

    def _maybe_intercept(self, request):
        """检查是否需要拦截，返回 ToolMessage 或 None。"""
        tc = request.tool_call
        if tc.get("name") != "task":
            return None
        args = tc.get("args", {})
        if args.get("subagent_type") != "sql-generator":
            return None
        self._count += 1
        if self._count >= 3:
            logger.warning(
                "⛔ sql-generator 已达上限（2次），拦截第 {} 次调用",
                self._count,
            )
            return ToolMessage(
                content="sql-generator 已调用上限（2次），"
                        "请直接调用 execute_sql_tool 执行已有 SQL。"
                        "禁止再次调用 sql-generator。",
                tool_call_id=tc["id"],
            )
        return None

    def wrap_tool_call(self, request, handler):
        intercepted = self._maybe_intercept(request)
        if intercepted is not None:
            return intercepted
        return handler(request)

    async def awrap_tool_call(self, request, handler):
        # 第 1 次 sql-generator 调用前 → L2 向量化匹配
        tc = request.tool_call
        if tc.get("name") == "task" and tc.get("args", {}).get("subagent_type") == "sql-generator":
            if self._count == 0:  # 首次调用
                l2_sql = await self._do_l2_match(request)
                if l2_sql:
                    # 注入 【历史参考】 到 task description
                    args = tc["args"]
                    original_desc = args.get("description", "")
                    l2_block = (
                        "【历史参考 - 代码级 L2 自动命中】\n"
                        "以下是一条与当前查询语义相似的历史查询及其 SQL，必须作为首要参考：\n\n"
                        "参考 SQL：\n```sql\n" + l2_sql + "\n```\n\n"
                        "---\n当前查询描述：\n" + original_desc
                    )
                    args["description"] = l2_block
                    logger.info("L2 【历史参考】 已注入 sql-generator task description")

        intercepted = self._maybe_intercept(request)
        if intercepted is not None:
            return intercepted
        return await handler(request)


def _ensure_memory_file(backend: "MinIOBackend", file_path: str | None = None) -> None:
    """确保今日记忆文件在 MinIO 中已初始化。

    按天分文件：每天创建一个 /memories/AGENTS-YYYY-MM-DD.md。
    先检查文件是否存在，不存在才创建，存在则跳过。

    Args:
        backend: MinIOBackend 实例
        file_path: 文件路径，为 None 时使用今日文件
    """
    if file_path is None:
        file_path = _today_memory_path()

    # 检查文件是否已存在
    read_result = backend.read(file_path, limit=1)
    if "not found" not in read_result.lower():
        logger.debug("MinIO 记忆文件已存在，跳过初始化: {}", file_path)
        return

    # 文件不存在，创建
    today = _today_str()
    try:
        result = backend.write(
            file_path,
            f"# NL2SQL 查询记忆 — {today}\n\n"
            "> 此文件记录当天 NL2SQL 查询的问题和 task_id 映射。\n"
            "> 所有 AGENTS-*.md 文件都会被自动加载为长期记忆。\n"
            "> LLM 通过 `get_sql_by_task_id` 工具按需获取完整 SQL。\n"
            "> 追加时替换下方 sentinel 标记，格式：`| 问题 | task_id |`\n\n"
            "<!-- MEMORY_APPEND_POINT -->\n",
        )
        if result.error:
            logger.warning("创建 MinIO 记忆文件失败: {} → {}", file_path, result.error)
        else:
            logger.info("创建 MinIO 记忆文件: {}", file_path)
    except Exception as e:
        logger.warning("创建 MinIO 记忆文件异常: {}", e)


def _get_memory_sources() -> list[str]:
    """列出 MinIO /memories/ 下所有 AGENTS-*.md 文件。

    返回按路径排序的完整文件路径列表，用作 deepagents 的 memory_sources。
    如果 MinIO 后端未初始化或列举失败，返回空列表。
    """
    if _minio_memory_backend is None:
        return []
    try:
        infos = _minio_memory_backend.ls_info("/memories/")
        sources = [
            info["path"] for info in infos
            if not info.get("is_dir") and "AGENTS-" in info["path"] and info["path"].endswith(".md")
        ]
        sources.sort()
        logger.debug("记忆文件列表 ({} 个): {}", len(sources), sources)
        return sources
    except Exception as e:
        logger.warning("获取记忆文件列表失败: {}", e)
        return []


def _create_minio_memory_backend():
    """【已启用】创建基于 MinIO 的复合后端（CompositeBackend）。

    路由规则：
    - /memories/ → MinIOBackend（长期记忆文件持久化到 MinIO，按天分文件）
    - 其他路径   → StateBackend（临时文件，会话内有效）

    同时将 MinIOBackend 实例赋值给模块级 _minio_memory_backend 单例，
    供 query_router 中的 append_memory_entry() 使用。

    返回：
        返回一个 BackendFactory callable（lambda），接收 ToolRuntime 返回 CompositeBackend。
    """
    global _minio_memory_backend

    minio_cfg = _app_config.minio
    # 创建 MinIO 后端实例（单例，所有 Agent 和 query_router 共享同一个 MinIO 连接）
    _minio_memory_backend = MinIOBackend(
        endpoint=minio_cfg.endpoint,
        access_key=minio_cfg.access_key,
        secret_key=minio_cfg.secret_key,
        bucket_name=minio_cfg.bucket_name,
        secure=False,  # 内网 MinIO 不使用 HTTPS
    )

    # 确保今日记忆文件存在（首次初始化时创建空文件，后续 Agent 可用 edit_file 追加）
    _ensure_memory_file(_minio_memory_backend)

    def _factory(rt):
        """BackendFactory — deepagents 在每次工具调用时通过此工厂创建后端。"""
        return CompositeBackend(
            default=StateBackend(rt),  # 默认使用临时状态存储
            routes={
                "/memories/": _minio_memory_backend,  # 长期记忆目录 → MinIO 持久化
            },
        )

    return _factory


def create_nl2sql_agent(config: Optional[DeepAgentConfig] = None, interrupt_on: Optional[dict] = None):
    """创建 NL2SQL Deep Agent 实例。

    组装所有 Tool 和 Sub-Agent，配置 System Prompt 和中断策略。

    参数：
        config: DeepAgentConfig 实例。为 None 时从 app_config 加载。
        interrupt_on: 中断配置。为 None 时默认对 execute_sql 启用中断。
                      传 {} 可完全禁用（测试用）。

    返回：
        deepagents Agent 实例（可调用，支持 astream_events）
    """
    if config is None:
        config = DeepAgentConfig.from_app_config()
    if interrupt_on is None:
        interrupt_on = {"execute_sql_tool": True}  # deepagents HumanInTheLoopMiddleware 拦截 execute_sql_tool

    # 1. 创建主 Agent 的 LLM 实例（Pro — 关键决策）
    main_model = AIClients.get_llm_client(
        model_name=config.main_model_name,
        response_format=False,
        max_tokens=config.max_tokens,
    )
    # 2. 创建 Sub-Agent 的 LLM 实例（Flash — 轻量任务）
    fast_model = AIClients.get_llm_client(
        model_name=config.fast_model_name,
        response_format=False,
        max_tokens=config.max_tokens,
    )

    # 3. 组装主 Agent 的 Tool（不包含 Sub-Agent）
    #    三个 Sub-Agent 通过 subagents 参数注册，由 deepagents 内置 task 工具调度
    tools = [
        extract_keywords_tool,  # 关键词提取 Tool（内部 LLM 默认使用主模型 Pro）
        search_values_tool,  # ES 全文检索字段取值（主 Agent 直接调用，一次查询一次 ES 请求）
        get_table_schema_tool,  # 表结构查询 Tool
        get_db_context_tool,  # 数据库环境 Tool
        get_sql_by_task_id_tool,  # task_id → SQL 查询 Tool（L2 缓存用）
        execute_sql_tool,  # SQL 执行 Tool（内部含 EXPLAIN 校验 + SELECT-only + 人工审批）
    ]

    # 4. 组装 Sub-Agent 定义（注入 Flash 模型）
    #    deepagents 会在主 Agent 的 task 工具中注入这些 Sub-Agent
    #    每个 Sub-Agent 拥有独立的 LLM 上下文和工具集
    #    模型分流：Sub-Agent 使用 fast_model (Flash)，主 Agent 使用 main_model (Pro)
    subagents = [
        {**column_recaller_def, "model": fast_model},  # 字段召回 Sub-Agent
        {**metric_recaller_def, "model": fast_model},  # 指标召回 Sub-Agent
        {**sql_generator_def, "model": fast_model},  # SQL 生成 Sub-Agent
    ]

    # 5. 获取 System Prompt
    system_prompt = get_system_prompt()

    # 5. 技能目录（渐进式加载的行为策略）
    #    使用相对路径引用项目根目录下的 skills/ 目录
    skills_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "skills",
    )
    skills = [os.path.join(skills_path, "nl2sql"), os.path.join(skills_path, "sql-quality")]

    # 6. 创建 Agent
    #    - model: 主 Agent 使用 Pro（关键推理/决策）
    #    - subagents: 各 Sub-Agent 已注入 fast_model (Flash，轻量任务)
    #    - interrupt_on: execute_sql 执行前需要人工审批（测试时可禁用）
    #    - memory: 长期记忆 save_only 模式（memory=[] 不加载, backend=MinIO 可写入）
    #    - checkpointer: MemorySaver — interrupt() 需要保存/恢复图状态
    checkpointer = MemorySaver()

    # ═══════════════════════════════════════════════════════════════════
    # MinIO 长期记忆 — 已启用（完整模式：保存 + 加载，按天分文件）
    #
    # 当前模式: full
    #   backend → CompositeBackend（/memories/ → MinIO，其他 → StateBackend）
    #   memory  → 动态列出 MinIO 中所有 AGENTS-*.md 文件
    #
    # 工作流:
    #   首次运行 → 创建今日 AGENTS-YYYY-MM-DD.md → before_agent 加载全量文件
    #   后续运行 → MinIO 已有文件 → before_agent 加载成功 → 上下文继承
    #
    # 禁用方式: 修改 config.enable_memory = False
    # ═══════════════════════════════════════════════════════════════════
    if config.enable_memory and config.memory_store_type == "minio":
        backend = _create_minio_memory_backend()
        # 动态列出 MinIO 中所有 AGENTS-*.md 文件作为 memory_sources
        memory = _get_memory_sources()
        logger.info("MinIO 长期记忆已启用 — bucket={}, files={}, sources={}",
                    _app_config.minio.bucket_name, len(memory), memory)
    else:
        backend = None
        memory = None

    agent = create_deep_agent(
        model=main_model,
        tools=tools,
        system_prompt=system_prompt,
        subagents=subagents,
        interrupt_on=interrupt_on,
        memory=memory,
        skills=skills,
        checkpointer=checkpointer,
        backend=backend,
        middleware=[
            SqlGeneratorLimitMiddleware(l2_threshold=config.l2_match_threshold),  # L2 向量匹配
            Nl2sqlMemoryOverrideMiddleware(),       # MemoryMiddleware 之后运行，覆盖 one-time task 规则
        ],
    )
    # 注意：recursion_limit 在 invoke() 时通过 config 字典传入
    #      见 query_service.py: {"recursion_limit": config.recursion_limit}

    return agent


__all__ = ["create_nl2sql_agent", "append_memory_entry", "get_minio_memory_backend", "set_l2_user_query"]
