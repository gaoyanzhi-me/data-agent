from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState


# 合并召回信息
async def merge_retrieved_info(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    pass
