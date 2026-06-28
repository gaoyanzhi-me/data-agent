"""value_recaller Sub-Agent 定义 - 取值召回 Sub-Agent。

作为 deepagents 的 Sub-Agent，由主 Agent 通过内置 task 工具调度执行。
拥有独立的 LLM 上下文 + System Prompt + 工具集，与主 Agent 完全隔离。

输入：原始 query（由主 Agent 传入）
输出：精炼的取值摘要（返回给主 Agent）

设计约束：
- 与 `extract_keywords` 完全解耦：仅接收原始 query，独立推理需要检索的取值
- 内部 LLM 实例由 deepagents 框架自动创建和管理
"""

from __future__ import annotations

from deepagents import SubAgent

from app.deep_agent.prompts import VALUE_RECALLER_PROMPT
from app.deep_agent.tools.search_values import search_values_tool

value_recaller_def: SubAgent = {
    "name": "value-recaller",
    "description": (
        "从数据库中检索与用户问题相关的字段取值。"
        "输入用户的原始问题，输出精炼的取值摘要（包含取值内容、所属字段、所属表）。"
        "此 Sub-Agent 拥有独立的取值检索推理能力，不依赖 extract_keywords 的输出。"
    ),
    "system_prompt": VALUE_RECALLER_PROMPT,
    "tools": [search_values_tool],
}


__all__ = ["value_recaller_def"]
