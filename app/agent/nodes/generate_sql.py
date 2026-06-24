from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState


# 生成sql
async def generate_sql(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    pass
