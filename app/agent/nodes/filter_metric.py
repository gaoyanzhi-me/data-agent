from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState

# 过滤指标信息
async def filter_metric(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    pass
