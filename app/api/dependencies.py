"""API 依赖项定义。

提供 Deep Agent 实例的依赖注入。
"""

from __future__ import annotations

from app.deep_agent.agent import create_nl2sql_agent


async def get_agent():
    """依赖注入：获取 Deep Agent 实例。

    当前每次请求创建新实例（长期记忆未启用）。
    未来启用记忆后改为单例 + LangGraph checkpointer。
    """
    return create_nl2sql_agent()
