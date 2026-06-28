"""metric_recaller Sub-Agent 定义 - 指标召回 Sub-Agent。

作为 deepagents 的 Sub-Agent，由主 Agent 通过内置 task 工具调度执行。
拥有独立的 LLM 上下文 + System Prompt + 工具集，与主 Agent 完全隔离。

输入：原始 query（由主 Agent 传入）
输出：精炼的指标摘要（返回给主 Agent）

设计约束：
- 与 `extract_keywords` 完全解耦：仅接收原始 query，独立推理需要检索的指标
- 内部 LLM 实例由 deepagents 框架自动创建和管理
"""

from __future__ import annotations

from deepagents import SubAgent

from app.deep_agent.prompts import METRIC_RECALLER_PROMPT
from app.deep_agent.tools.search_metrics import search_metrics_tool

metric_recaller_def: SubAgent = {
    "name": "metric-recaller",
    "description": (
        "从数据库中检索与用户问题相关的业务指标。"
        "输入用户的原始问题，输出精炼的指标摘要（包含指标名、描述、相关字段）。"
        "此 Sub-Agent 拥有独立的指标检索推理能力，不依赖 extract_keywords 的输出。"
    ),
    "system_prompt": METRIC_RECALLER_PROMPT,
    "tools": [search_metrics_tool],
}


__all__ = ["metric_recaller_def"]
