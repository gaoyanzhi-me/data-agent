"""Deep Agent 模块 - data_agent Deep Agents 改造核心层。

将原有 LangGraph 固定 DAG 改造为动态 Agent 循环，
封装检索/执行能力为 Tool，支持 Sub-Agent 并行委派。

模块结构：
- tools/：所有 LangChain Tool 定义
- sub_agents/：Sub-Agent 实现（隔离上下文）
- backends/：可插拔存储后端（MinIOBackend 等）
- prompts.py：System Prompt + Sub-Agent Prompts
- agent.py：create_nl2sql_agent() 工厂函数
- config.py：Agent 配置
"""

from app.deep_agent.agent import create_nl2sql_agent
from app.deep_agent.config import DeepAgentConfig

__all__ = ["create_nl2sql_agent", "DeepAgentConfig"]
