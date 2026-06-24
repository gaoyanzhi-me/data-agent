from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState


# 执行sql
async def execute_sql(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    pass
