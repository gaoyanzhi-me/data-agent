"""sql_generator Sub-Agent 定义 - SQL 生成专用子智能体。

作为 deepagents 的 Sub-Agent，由主 Agent 通过内置 task 工具调度执行。
拥有独立的 LLM 上下文 + System Prompt + 工具集，与主 Agent 完全隔离。

输入：主 Agent 传入的检索信息摘要 + 用户原始问题
输出：完整可执行的 SQL 语句

设计约束：
- 隔离上下文：SQL 生成不准看到三路召回的原始大结果（从文件读取摘要）
- 工具集：仅拥有 get_table_schema（查表结构）和 validate_sql（校验）
- 不拥有 execute_sql（执行权在主 Agent，且需审批）
"""

from __future__ import annotations

from deepagents import SubAgent

from app.deep_agent.prompts import SQL_GENERATOR_PROMPT
from app.deep_agent.tools.get_table_schema import get_table_schema_tool
from app.deep_agent.tools.validate_sql import validate_sql_tool

sql_generator_def: SubAgent = {
    "name": "sql-generator",
    "description": (
        "SQL生成专用子智能体。输入用户问题和检索到的表/字段/指标信息，"
        "输出完整可执行的 MySQL SELECT 语句。"
        "此 Sub-Agent 拥有独立的 SQL 生成上下文，可以调用 get_table_schema "
        "查看表结构，以及 validate_sql 校验语法，但不能执行 SQL。"
        "SQL 执行权在主 Agent 手中，且需要用户审批。"
    ),
    "system_prompt": SQL_GENERATOR_PROMPT,
    "tools": [get_table_schema_tool, validate_sql_tool],
}


__all__ = ["sql_generator_def"]
