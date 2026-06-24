from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState


# 验证sql
async def validate_sql(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    pass
