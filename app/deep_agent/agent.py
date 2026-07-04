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

from typing import Optional

from deepagents import create_deep_agent
from deepagents.backends.composite import CompositeBackend
from deepagents.backends.state import StateBackend
from langchain.agents.middleware.types import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import SystemMessage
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


def _ensure_memory_file(backend: "MinIOBackend") -> None:
    """确保 /memories/AGENTS.md 文件在 MinIO 中已初始化。

    首次运行时文件不存在，创建带有表头的空记忆文件。
    后续运行时文件已存在，此操作无副作用（MinIOBackend.write 文件存在时返回 error，此处忽略）。
    """
    try:
        result = backend.write(
            "/memories/AGENTS.md",
            "# NL2SQL 查询记忆\n\n"
            "> 此文件自动记录每次 NL2SQL 查询，供后续查询参考。\n"
            "> 每次追加时替换下方 sentinel 标记即可，格式：`| 时间 | 问题 | SQL | 行数 |`\n\n"
            "<!-- MEMORY_APPEND_POINT -->\n",
        )
        logger.info("初始化 MinIO 记忆文件: /memories/AGENTS.md → {}", "创建成功" if not result.error else f"已存在 ({result.error})")
    except Exception as e:
        logger.warning("初始化 MinIO 记忆文件失败（已存在则忽略）: {}", e)


def _create_minio_memory_backend():
    """【已启用】创建基于 MinIO 的复合后端（CompositeBackend）。

    路由规则：
    - /memories/ → MinIOBackend（长期记忆文件持久化到 MinIO）
    - 其他路径   → StateBackend（临时文件，会话内有效）

    依赖：
    1. 确保 MinIO 服务可访问，yaml 中配置正确
    2. DeepAgentConfig.enable_memory = True, memory_store_type = "minio"

    返回：
        返回一个 BackendFactory callable（lambda），接收 ToolRuntime 返回 CompositeBackend。
    """

    minio_cfg = _app_config.minio
    # 创建 MinIO 后端实例（单例，所有 Agent 共享同一个 MinIO 连接）
    _minio_backend = MinIOBackend(
        endpoint=minio_cfg.endpoint,
        access_key=minio_cfg.access_key,
        secret_key=minio_cfg.secret_key,
        bucket_name=minio_cfg.bucket_name,
        secure=False,  # 内网 MinIO 不使用 HTTPS
    )

    # 确保 /memories/AGENTS.md 文件存在（首次初始化时创建空文件，后续 Agent 可用 edit_file 追加）
    _ensure_memory_file(_minio_backend)

    def _factory(rt):
        """BackendFactory — deepagents 在每次工具调用时通过此工厂创建后端。"""
        return CompositeBackend(
            default=StateBackend(rt),  # 默认使用临时状态存储
            routes={
                "/memories/": _minio_backend,  # 长期记忆目录 → MinIO 持久化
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
    import os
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
        middleware=[Nl2sqlMemoryOverrideMiddleware()],  # MemoryMiddleware 之后运行，覆盖 one-time task 规则
    )
    # 注意：recursion_limit 在 invoke() 时通过 config 字典传入
    #      见 query_service.py: {"recursion_limit": config.recursion_limit}

    return agent


__all__ = ["create_nl2sql_agent"]
