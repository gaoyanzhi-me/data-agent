"""Deep Agent 工厂 - create_nl2sql_agent() 函数。

基于 `deepagents.create_deep_agent` 创建 NL2SQL Agent 实例。
组装所有 Tool 和 Sub-Agent，配置 System Prompt 和中断策略。

核心架构（双模型）：
- 主 Agent：DeepSeek-V4-Pro（关键推理/决策） + 5 个 Tool + 3 个 Sub-Agent
- Sub-Agent：DeepSeek-V4-Flash（轻量任务：召回/生成）
- 三路并行（extract_keywords + 2 个召回 Sub-Agent）+ 1 路 SQL 生成 Sub-Agent
- search_values 作为主 Agent 直接工具（不通过 Sub-Agent），一次查询一次 ES 请求
- 长期记忆已启用完整模式：MinIO 保存 + 加载，sources=["/memories/AGENTS.md"]
- execute_sql 执行前通过 deepagents HumanInTheLoopMiddleware 中断，由 QueryService 检测并恢复
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Optional

from deepagents import create_deep_agent
from deepagents.backends.composite import CompositeBackend
from deepagents.backends.state import StateBackend
from langchain.agents.middleware.types import AgentMiddleware, ModelRequest
from langchain_core.messages import SystemMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver

from app.clients.ai_clients import AIClients
from app.conf.app_config import app_config as _app_config
from app.core.log import logger
from app.deep_agent.backends import MinIOBackend
from app.deep_agent.config import DeepAgentConfig
from app.deep_agent.prompts import get_system_prompt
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
    execute_sql_tool,
)

# ── MinIO 记忆后端（模块级单例）───────────────────────────────────────
# 延迟初始化，首次调用 create_nl2sql_agent 时创建，之后所有 Agent 和
# query_router 共享同一连接。

_minio_memory_backend: Optional[MinIOBackend] = None


def get_minio_memory_backend() -> Optional[MinIOBackend]:
    """获取 MinIO 记忆后端（模块级单例）。"""
    return _minio_memory_backend


def append_memory_entry(user_query: str, sql: str, row_count: int) -> bool:
    """将一次查询记录追加到 MinIO /memories/AGENTS.md。

    在 query_router 保存完对话后调用，100% 可靠，不依赖 Agent 行为。

    Args:
        user_query: 用户原始问题
        sql: 生成的 SQL（换行会被空格替代）
        row_count: 查询返回的行数

    Returns:
        True 如果写入成功
    """
    global _minio_memory_backend
    if _minio_memory_backend is None:
        logger.warning("MinIO 记忆后端未初始化，跳过记忆写入")
        return False

    # 当前 UTC 时间 → 北京时间字符串
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    # SQL 压缩为一行（换行 → 空格，防破坏 Markdown 表格）
    sql_oneline = sql.replace("\n", " ").replace("|", "\\|") if sql else "(无)"

    # 用户问题中如有 | 也转义
    query_safe = user_query.replace("|", "\\|")

    edit_result = _minio_memory_backend.edit(
        file_path="/memories/AGENTS.md",
        old_string="<!-- MEMORY_APPEND_POINT -->",
        new_string=(
            f"| {now} | {query_safe} | {sql_oneline} | {row_count} 行 |\n"
            "<!-- MEMORY_APPEND_POINT -->"
        ),
    )

    if edit_result.error:
        logger.warning("写入记忆失败: {}", edit_result.error)
        return False

    logger.info("记忆写入成功: {} → {} 行", user_query[:30], row_count)
    return True


# ── NL2SQL 记忆规则覆盖中间件 ──────────────────────────────────────────
# MemoryMiddleware 注入的 <memory_guidelines> 包含"不为 one-time task 保存"
# 的规则，而 NL2SQL 每次查询的 SQL/字段选择对后续查询有价值，必须覆盖此规则。


class Nl2sqlMemoryOverrideMiddleware(AgentMiddleware):
    """在 MemoryMiddleware 之后运行，将 <memory_guidelines> 中的
    'one-time task' 禁止规则替换为 NL2SQL 专用版本。

    注入顺序：
        MemoryMiddleware → 追加 <memory_guidelines>
        → Nl2sqlMemoryOverrideMiddleware → 替换 one-time task 规则
    """

    def modify_request(self, request: ModelRequest) -> ModelRequest:
        if request.system_message is None:
            return request

        text = request.system_message.text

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
            "are valuable future context and MUST be saved to `/memories/AGENTS.md`."
        )

        if old_line not in text:
            return request

        text = text.replace(old_line, new_line)
        new_msg = SystemMessage(content=text)
        return request.override(system_message=new_msg)


class SqlGeneratorLimitMiddleware(AgentMiddleware):
    """限制 sql-generator Sub-Agent 最多调用 2 次（程序级硬拦截）。

    System Prompt 已明确「sql-generator 最多 2 次，绝不可调用第 3 次」，
    但 LLM（DeepSeek-V4-Pro）偶尔会违规。此中间件通过 wrap_tool_call 钩子
    在工具调用层面前置拦截，第 3 次调用直接返回 ToolMessage 阻止执行，
    并提示 Agent 立即调用 execute_sql_tool。"""

    def __init__(self):
        super().__init__()
        self._count = 0  # 实例计数器（每个 query 创建新 Agent + 新中间件实例）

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
        intercepted = self._maybe_intercept(request)
        if intercepted is not None:
            return intercepted
        return await handler(request)


def _ensure_memory_file(backend: "MinIOBackend") -> None:
    """确保 /memories/AGENTS.md 文件在 MinIO 中已初始化。

    先检查文件是否存在，不存在才创建，存在则跳过。
    """
    file_path = "/memories/AGENTS.md"

    # 检查文件是否已存在
    read_result = backend.read(file_path, limit=1)
    if "not found" not in read_result.lower():
        logger.debug("MinIO 记忆文件已存在，跳过初始化: {}", file_path)
        return

    # 文件不存在，创建
    try:
        result = backend.write(
            file_path,
            "# NL2SQL 查询记忆\n\n"
            "> 此文件自动记录每次 NL2SQL 查询，供后续查询参考。\n"
            "> 每次追加时替换下方 sentinel 标记即可，格式：`| 时间 | 问题 | SQL | 行数 |`\n\n"
            "<!-- MEMORY_APPEND_POINT -->\n",
        )
        if result.error:
            logger.warning("创建 MinIO 记忆文件失败: {} → {}", file_path, result.error)
        else:
            logger.info("创建 MinIO 记忆文件: {}", file_path)
    except Exception as e:
        logger.warning("创建 MinIO 记忆文件异常: {}", e)


def _create_minio_memory_backend():
    """【已启用】创建基于 MinIO 的复合后端（CompositeBackend）。

    路由规则：
    - /memories/ → MinIOBackend（长期记忆文件持久化到 MinIO）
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

    # 确保 /memories/AGENTS.md 文件存在（首次初始化时创建空文件，后续 Agent 可用 edit_file 追加）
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
    # MinIO 长期记忆 — 已启用（完整模式：保存 + 加载）
    #
    # 当前模式: full
    #   backend → CompositeBackend（/memories/ → MinIO，其他 → StateBackend）
    #   memory  → memory_sources（MemoryMiddleware 管理 AGENTS.md 读写）
    #
    # 工作流:
    #   首次运行 → MinIO 无文件 → before_agent 静默跳过 → 注入保存指南
    #   后续运行 → MinIO 有文件 → before_agent 加载成功 → 上下文继承
    #
    # 禁用方式: 修改 config.enable_memory = False
    # ═══════════════════════════════════════════════════════════════════
    if config.enable_memory and config.memory_store_type == "minio":
        backend = _create_minio_memory_backend()
        # 始终传递 memory_sources，让 MemoryMiddleware 管理 AGENTS.md 文件
        # 首次运行：MinIO 中无文件 → before_agent 加载静默跳过 → 注入指南 → Agent 知道保存路径
        # 后续运行：MinIO 中有文件 → before_agent 加载成功 → 上下文继承
        memory = config.memory_sources
        logger.info("MinIO 长期记忆已启用 — bucket={}, load={}, sources={}",
                    _app_config.minio.bucket_name, config.memory_load_enabled, memory)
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
            SqlGeneratorLimitMiddleware(),          # 硬拦截 sql-generator 第 3 次调用
            Nl2sqlMemoryOverrideMiddleware(),       # MemoryMiddleware 之后运行，覆盖 one-time task 规则
        ],
    )
    # 注意：recursion_limit 在 invoke() 时通过 config 字典传入
    #      见 query_service.py: {"recursion_limit": config.recursion_limit}

    return agent


__all__ = ["create_nl2sql_agent", "append_memory_entry", "get_minio_memory_backend"]
