"""Sub-Agent 定义导出。

两个召回 Sub-Agent + 一个 SQL 生成 Sub-Agent 以 deepagents.SubAgent TypedDict 格式定义，
由主 Agent 的 create_deep_agent(subagents=[...]) 参数注册。

⚠️ search_values（ES 全文检索）不再通过 value-recaller Sub-Agent 调度。
它作为主 Agent 的直接工具，避免 Sub-Agent LLM 循环调用导致 ES 请求爆炸。

deepagents 框架会：
1. 为每个 Sub-Agent 自动创建独立的 LLM 实例
2. 通过内置 task 工具暴露给主 Agent 调度
3. 管理 Sub-Agent 的独立上下文和工具执行
"""

from app.deep_agent.sub_agents.column_recaller import column_recaller_def
from app.deep_agent.sub_agents.metric_recaller import metric_recaller_def
from app.deep_agent.sub_agents.sql_generator import sql_generator_def

__all__ = [
    "column_recaller_def",
    "metric_recaller_def",
    "sql_generator_def",
]
