"""Sub-Agent 定义导出。

三个 Sub-Agent 以 deepagents.SubAgent TypedDict 格式定义，
由主 Agent 的 create_deep_agent(subagents=[...]) 参数注册。

deepagents 框架会：
1. 为每个 Sub-Agent 自动创建独立的 LLM 实例
2. 通过内置 task 工具暴露给主 Agent 调度
3. 管理 Sub-Agent 的独立上下文和工具执行
"""

from app.deep_agent.sub_agents.column_recaller import column_recaller_def
from app.deep_agent.sub_agents.metric_recaller import metric_recaller_def
from app.deep_agent.sub_agents.sql_generator import sql_generator_def
from app.deep_agent.sub_agents.value_recaller import value_recaller_def

__all__ = [
    "column_recaller_def",
    "metric_recaller_def",
    "sql_generator_def",
    "value_recaller_def",
]
