"""Deep Agent 工厂 - create_nl2sql_agent() 函数。

基于 `deepagents.create_deep_agent` 创建 NL2SQL Agent 实例。
组装所有 Tool 和 Sub-Agent，配置 System Prompt 和中断策略。

核心架构：
- 主 Agent：DeepSeek-V4-Pro LLM + 5 个 Tool + 3 个 Sub-Agent
- 四路 LLM（extract_keywords + 3 个 Sub-Agent）全并行执行
- 长期记忆保留但不启用（memory=None），每次 invoke() 创建全新上下文
- execute_sql 执行前需要人工审批（interrupt_on）
"""

from __future__ import annotations

from typing import Optional

from deepagents import create_deep_agent
from langchain_openai import ChatOpenAI

from app.deep_agent.config import DeepAgentConfig
from app.deep_agent.prompts import get_system_prompt
from app.deep_agent.sub_agents import (
    column_recaller_def,
    metric_recaller_def,
    value_recaller_def,
)
from app.deep_agent.tools import (
    extract_keywords_tool,
    get_table_schema_tool,
    get_db_context_tool,
    validate_sql_tool,
    execute_sql_tool,
)


def create_nl2sql_agent(config: Optional[DeepAgentConfig] = None):
    """创建 NL2SQL Deep Agent 实例。

    组装所有 Tool 和 Sub-Agent，配置 System Prompt 和中断策略。

    参数：
        config: DeepAgentConfig 实例。为 None 时从 app_config 加载。

    返回：
        deepagents Agent 实例（可调用，支持 astream_events）
    """
    if config is None:
        config = DeepAgentConfig.from_app_config()

    # 1. 创建主 Agent 的 LLM 实例
    model = ChatOpenAI(
        model=config.model_name,
        openai_api_base=config.openai_api_base,
        openai_api_key=config.api_key,
        temperature=config.temperature,
        max_tokens=config.max_tokens,
    )

    # 2. 组装主 Agent 的 Tool（不包含 Sub-Agent）
    #    三个 Sub-Agent 通过 subagents 参数注册，由 deepagents 内置 task 工具调度
    tools = [
        extract_keywords_tool,      # 关键词提取 Tool（第4路 LLM，与3个Sub-Agent并行）
        get_table_schema_tool,      # 表结构查询 Tool
        get_db_context_tool,        # 数据库环境 Tool
        validate_sql_tool,          # SQL 校验 Tool（EXPLAIN）
        execute_sql_tool,           # SQL 执行 Tool（SELECT-only + 人工审批）
    ]

    # 3. 组装 Sub-Agent 定义
    #    deepagents 会在主 Agent 的 task 工具中注入这些 Sub-Agent
    #    每个 Sub-Agent 拥有独立的 LLM 上下文和工具集
    subagents = [
        column_recaller_def,       # 字段召回 Sub-Agent（独立 LLM + Qdrant）
        metric_recaller_def,       # 指标召回 Sub-Agent（独立 LLM + Qdrant）
        value_recaller_def,        # 取值召回 Sub-Agent（独立 LLM + ES）
    ]

    # 4. 获取 System Prompt
    system_prompt = get_system_prompt()

    # 5. 创建 Agent
    #    - interrupt_on: execute_sql 执行前需要人工审批
    #    - memory: 长期记忆暂不启用（每次 invoke() 创建全新上下文）
    #    - skills: Phase 2 通过 skills/ 目录注入
    agent = create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=system_prompt,
        subagents=subagents,
        interrupt_on={"execute_sql": True},
        memory=None,               # 长期记忆：保留但不启用
        skills=None,               # Phase 2 启用
    )

    return agent


__all__ = ["create_nl2sql_agent"]
