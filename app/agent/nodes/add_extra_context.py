from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState


# 添加额外上下文信息
async def add_extra_context(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    pass
