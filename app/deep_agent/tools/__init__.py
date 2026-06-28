"""Deep Agent Tools - LangChain Tool 定义。

包含所有封装为 Tool 的能力：
- extract_keywords：从用户问题中提取关键词（独立 Tool）
- search_columns：Qdrant 向量检索字段（供 column-recaller Sub-Agent 使用）
- search_metrics：Qdrant 向量检索指标（供 metric-recaller Sub-Agent 使用）
- search_values：ES 全文检索字段取值（供 value-recaller Sub-Agent 使用）
- get_table_schema：获取表结构信息
- get_db_context：获取数据库环境信息
- validate_sql：EXPLAIN 校验 SQL 语法
- execute_sql：执行 SQL 查询（需审批）
"""

from app.deep_agent.tools.execute_sql import execute_sql_tool
from app.deep_agent.tools.extract_keywords import extract_keywords_tool
from app.deep_agent.tools.get_db_context import get_db_context_tool
from app.deep_agent.tools.get_table_schema import get_table_schema_tool
from app.deep_agent.tools.search_columns import search_columns_tool
from app.deep_agent.tools.search_metrics import search_metrics_tool
from app.deep_agent.tools.search_values import search_values_tool
from app.deep_agent.tools.validate_sql import validate_sql_tool

__all__ = [
    "extract_keywords_tool",
    "search_columns_tool",
    "search_metrics_tool",
    "search_values_tool",
    "get_table_schema_tool",
    "get_db_context_tool",
    "validate_sql_tool",
    "execute_sql_tool",
]
