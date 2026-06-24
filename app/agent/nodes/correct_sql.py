from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState


# 修正sql
async def correct_sql(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    pass
