"""Deep Agent 工厂 - create_nl2sql_agent() 函数。

基于 `deepagents.create_deep_agent` 创建 NL2SQL Agent 实例。
组装所有 Tool 和 Sub-Agent，配置 System Prompt 和中断策略。

核心架构：
- 主 Agent：DeepSeek-V4-Pro LLM + 6 个 Tool + 3 个 Sub-Agent
- 三路 LLM（extract_keywords + 2 个召回 Sub-Agent）全并行执行 + 1 路 SQL 生成 Sub-Agent
- search_values 作为主 Agent 直接工具（不通过 Sub-Agent），一次查询一次 ES 请求
- 长期记忆保留但不启用（memory=None），每次 invoke() 创建全新上下文
- execute_sql 执行前需要人工审批（interrupt_on）
"""

from __future__ import annotations

from typing import Optional

from deepagents import create_deep_agent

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
    validate_sql_tool,
    execute_sql_tool,
)


def create_nl2sql_agent(config: Optional[DeepAgentConfig] = None, interrupt_on: Optional[dict] = None):
    """创建 NL2SQL Deep Agent 实例。

    组装所有 Tool 和 Sub-Agent，配置 System Prompt 和中断策略。

    参数：
        config: DeepAgentConfig 实例。为 None 时从 app_config 加载。
        interrupt_on: 中断配置。为 None 时使用默认配置（execute_sql 需审批）。
                      测试时可传入 {} 禁用中断。

    返回：
        deepagents Agent 实例（可调用，支持 astream_events）
    """
    if config is None:
        config = DeepAgentConfig.from_app_config()
    if interrupt_on is None:
        interrupt_on = {"execute_sql": True}

    # 1. 创建主 Agent 的 LLM 实例（复用 AIClients 单例）
    model = AIClients.get_llm_client(
        response_format=False,
        max_tokens=config.max_tokens,
    )

    # 2. 组装主 Agent 的 Tool（不包含 Sub-Agent）
    #    三个 Sub-Agent 通过 subagents 参数注册，由 deepagents 内置 task 工具调度
    tools = [
        extract_keywords_tool,      # 关键词提取 Tool（与 Sub-Agent 并行）
        search_values_tool,         # ES 全文检索字段取值（主 Agent 直接调用，一次查询一次 ES 请求）
        get_table_schema_tool,      # 表结构查询 Tool
        get_db_context_tool,        # 数据库环境 Tool
        validate_sql_tool,          # SQL 校验 Tool（EXPLAIN）
        execute_sql_tool,           # SQL 执行 Tool（SELECT-only + 人工审批）
    ]

    # 3. 组装 Sub-Agent 定义
    #    deepagents 会在主 Agent 的 task 工具中注入这些 Sub-Agent
    #    每个 Sub-Agent 拥有独立的 LLM 上下文和工具集
    #    ⚠️ search_values 不再通过 value-recaller Sub-Agent —— 它作为主 Agent 直接工具，
    #    避免 Sub-Agent LLM 循环调用导致 ES 请求爆炸
    subagents = [
        column_recaller_def,       # 字段召回 Sub-Agent（独立 LLM + Qdrant）
        metric_recaller_def,       # 指标召回 Sub-Agent（独立 LLM + Qdrant）
        sql_generator_def,         # SQL 生成 Sub-Agent（独立 LLM + 表结构/校验）
    ]

    # 4. 获取 System Prompt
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
    #    - interrupt_on: execute_sql 执行前需要人工审批（测试时可禁用）
    #    - memory: 长期记忆暂不启用（每次 invoke() 创建全新上下文）
    agent = create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=system_prompt,
        subagents=subagents,
        interrupt_on=interrupt_on,
        memory=None,               # 长期记忆：保留但不启用
        skills=skills,             # Phase 2 启用两个技能
    )
    # 注意：recursion_limit 在 invoke() 时通过 config 字典传入
    #      见 query_service.py: {"recursion_limit": config.recursion_limit}

    return agent


__all__ = ["create_nl2sql_agent"]
