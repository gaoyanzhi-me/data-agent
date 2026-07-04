"""Deep Agent 工厂 - create_nl2sql_agent() 函数。

基于 `deepagents.create_deep_agent` 创建 NL2SQL Agent 实例。
组装所有 Tool 和 Sub-Agent，配置 System Prompt 和中断策略。

核心架构（双模型）：
- 主 Agent：DeepSeek-V4-Pro（关键推理/决策） + 5 个 Tool + 3 个 Sub-Agent
- Sub-Agent：DeepSeek-V4-Flash（轻量任务：召回/生成）
- 三路并行（extract_keywords + 2 个召回 Sub-Agent）+ 1 路 SQL 生成 Sub-Agent
- search_values 作为主 Agent 直接工具（不通过 Sub-Agent），一次查询一次 ES 请求
- 长期记忆保留但不启用（memory=None），每次 invoke() 创建全新上下文
- execute_sql 执行前通过 deepagents HumanInTheLoopMiddleware 中断，由 QueryService 检测并恢复
"""

from __future__ import annotations

from typing import Optional

from deepagents import create_deep_agent
from langgraph.checkpoint.memory import MemorySaver

from app.clients.ai_clients import AIClients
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
        extract_keywords_tool,      # 关键词提取 Tool（内部 LLM 默认使用主模型 Pro）
        search_values_tool,         # ES 全文检索字段取值（主 Agent 直接调用，一次查询一次 ES 请求）
        get_table_schema_tool,      # 表结构查询 Tool
        get_db_context_tool,        # 数据库环境 Tool
        execute_sql_tool,           # SQL 执行 Tool（内部含 EXPLAIN 校验 + SELECT-only + 人工审批）
    ]

    # 4. 组装 Sub-Agent 定义（注入 Flash 模型）
    #    deepagents 会在主 Agent 的 task 工具中注入这些 Sub-Agent
    #    每个 Sub-Agent 拥有独立的 LLM 上下文和工具集
    #    模型分流：Sub-Agent 使用 fast_model (Flash)，主 Agent 使用 main_model (Pro)
    subagents = [
        {**column_recaller_def, "model": fast_model},       # 字段召回 Sub-Agent
        {**metric_recaller_def, "model": fast_model},       # 指标召回 Sub-Agent
        {**sql_generator_def, "model": fast_model},         # SQL 生成 Sub-Agent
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
    #    - memory: 长期记忆暂不启用（每次 invoke() 创建全新上下文）
    #    - checkpointer: MemorySaver — interrupt() 需要保存/恢复图状态
    checkpointer = MemorySaver()
    agent = create_deep_agent(
        model=main_model,
        tools=tools,
        system_prompt=system_prompt,
        subagents=subagents,
        interrupt_on=interrupt_on,
        memory=None,               # 长期记忆：保留但不启用
        skills=skills,             # Phase 2 启用两个技能
        checkpointer=checkpointer, # Phase 5: 人在回路中断需要 checkpointer
    )
    # 注意：recursion_limit 在 invoke() 时通过 config 字典传入
    #      见 query_service.py: {"recursion_limit": config.recursion_limit}

    return agent


__all__ = ["create_nl2sql_agent"]
