"""数据智能体状态类型定义

定义 DataAgentState 及子状态结构，以及默认状态工厂函数。
"""

import copy
from typing import TypedDict

from app.models.es.value_info_es import ValueInfoEs
from app.models.qdrant.column_info_qdrant import ColumnInfoQdrant
from app.models.qdrant.metric_info_qdrant import MetricInfoQdrant


# 列信息封装实体
class ColumnInfoState(TypedDict):
    name: str
    type: str
    role: str
    examples: list
    description: str
    alias: list[str]


# 表信息封装实体
class TableInfoState(TypedDict):
    name: str
    role: str
    description: str
    columns: list[ColumnInfoState]


# 指标信息封装实体
class MetricInfoState(TypedDict):
    name: str
    description: str
    relevant_columns: list[str]
    alias: list[str]


class DateInfoState(TypedDict):
    date: str
    weekday: str
    quarter: str


class DBInfoState(TypedDict):
    version: str
    dialect: str


class DataAgentState(TypedDict):
    error: str  # 错误信息
    query: str  # 用户原始查询
    keywords: list[str]  # 提取的关键词
    recall_column_keywords: list[str]  # 提取的字段关键字
    recall_columns: list[ColumnInfoQdrant]  # Qdrant 字段召回结果
    recall_metric_keywords: list[str]  # 提取的指标关键字
    recall_metric: list[MetricInfoQdrant]  # Qdrant 指标召回结果
    recall_value_keywords: list[str]  # 提取的取值关键字
    recall_values: list[ValueInfoEs]  # ES 取值召回结果
    table_infos: list[TableInfoState]  # 可用表信息
    metric_infos: list[MetricInfoState]  # 可用指标信息
    date_info: DateInfoState  # 日期上下文
    db_info: DBInfoState  # 数据库环境
    sql: str  # 生成的 SQL


# ==================== 默认状态 ====================

DEFAULT_STATE: DataAgentState = {
    "error": "",  # 错误信息
    "query": "",  # 用户原始查询
    "keywords": [],  # 提取的关键词
    "recall_columns": [],  # Qdrant 字段召回结果
    "recall_metric": [],  # Qdrant 指标召回结果
    "recall_values": [],  # ES 取值召回结果
    "table_infos": [],  # 可用表信息
    "metric_infos": [],  # 可用指标信息
    "date_info": {
        "date": "",  # 当前日期
        "weekday": "",  # 星期几
        "quarter": "",  # 季度
    },
    "db_info": {
        "version": "",  # 数据库版本
        "dialect": "",  # SQL 方言
    },
    "sql": "",  # 生成的 SQL
}


def create_default_state(**overrides) -> DataAgentState:
    """创建默认状态，支持字段覆盖。

    用于初始化 LangGraph 工作流时的起始状态，
    可传入任意关键字段覆盖默认值。

    Args:
        **overrides: 要覆盖的字段键值对。

    Returns:
        DataAgentState: 新状态实例，包含默认值和覆盖值。

    Example:
        >>> state = create_default_state(
        ...     query="查询2025年销售额前三的地区",
        ...     db_info={"version": "8.0", "dialect": "mysql"}
        ... )
    """
    state = copy.deepcopy(DEFAULT_STATE)
    state.update(overrides)
    return state


def get_default_query_state() -> DataAgentState:
    """获取默认状态的深拷贝副本。

    Returns:
        DataAgentState: 默认状态副本，修改不影响全局常量 DEFAULT_STATE。
    """
    return copy.deepcopy(DEFAULT_STATE)


# ==================== 别名兼容 ====================

graph_default_state = DEFAULT_STATE
