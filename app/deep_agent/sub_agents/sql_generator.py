"""sql_generator Sub-Agent 定义 - SQL 生成专用子智能体。

作为 deepagents 的 Sub-Agent，由主 Agent 通过内置 task 工具调度执行。
拥有独立的 LLM 上下文 + System Prompt，与主 Agent 完全隔离。

输入：主 Agent 传入的检索信息摘要 + 表结构信息 + 用户原始问题
输出：完整可执行的 SQL 语句

设计约束：
- 隔离上下文：SQL 生成只基于主 Agent 提供的检索结果和表结构
- 工具集：无工具，直接生成 SQL
- 不拥有 execute_sql（执行权在主 Agent，且需审批）
"""

from __future__ import annotations

from deepagents import SubAgent

from app.deep_agent.prompts import SQL_GENERATOR_PROMPT

sql_generator_def: SubAgent = {
    "name": "sql-generator",
    "description": (
        "SQL生成专用子智能体。输入用户问题、检索到的表/字段/指标信息以及表结构信息，"
        "输出完整可执行的 MySQL SELECT 语句。"
        "此 Sub-Agent 没有工具，直接基于已有上下文生成 SQL，不能执行 SQL。"
        "SQL 执行权在主 Agent 手中，且需要用户审批。"
    ),
    "system_prompt": SQL_GENERATOR_PROMPT,
    "tools": [],
}


__all__ = ["sql_generator_def"]
