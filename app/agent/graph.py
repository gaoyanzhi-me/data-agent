from langgraph.graph import StateGraph, START, END

from app.agent.context import DataAgentContext
from app.agent.nodes.add_extra_context import AddExtraContextNode
from app.agent.nodes.correct_sql import CorrectSqlNode
from app.agent.nodes.execute_sql import ExecuteSqlNode
from app.agent.nodes.extract_keywords import ExtractKeywordsNode
from app.agent.nodes.filter_metric import FilterMetricNode
from app.agent.nodes.filter_table import FilterTableNode
from app.agent.nodes.generate_sql import GenerateSqlNode
from app.agent.nodes.merge_retrieved_info import MergeRetrievedInfoNode
from app.agent.nodes.recall_column import RecallColumnNode
from app.agent.nodes.recall_metric import RecallMetricNode
from app.agent.nodes.recall_value import RecallValueNode
from app.agent.nodes.validate_sql import ValidateSqlNode
from app.agent.state import DataAgentState


def my_router(state: DataAgentState):
    error = state.get("error")
    if error:
        return True
    else:
        return False


def create_query_graph() -> StateGraph:
    graph = StateGraph(state_schema=DataAgentState, context_schema=DataAgentContext)

    # 添加节点
    graph.add_node("extract_keywords_node", ExtractKeywordsNode())
    graph.add_node("recall_column_node", RecallColumnNode())
    graph.add_node("recall_value_node", RecallValueNode())
    graph.add_node("recall_metric_node", RecallMetricNode())
    graph.add_node("merge_retrieved_info_node", MergeRetrievedInfoNode())
    graph.add_node("filter_table_node", FilterTableNode())
    graph.add_node("filter_metric_node", FilterMetricNode())
    graph.add_node("add_extra_context_node", AddExtraContextNode())
    graph.add_node("generate_sql_node", GenerateSqlNode())
    graph.add_node("validate_sql_node", ValidateSqlNode())
    graph.add_node("correct_sql_node", CorrectSqlNode())
    graph.add_node("execute_sql_node", ExecuteSqlNode())

    # 添加边 - 第一部分：并行召回
    graph.add_edge(START, "extract_keywords_node")

    # 直接从 extract_keywords_node 分叉，实现并行
    graph.add_edge("extract_keywords_node", "recall_column_node")
    graph.add_edge("extract_keywords_node", "recall_value_node")
    graph.add_edge("extract_keywords_node", "recall_metric_node")

    # 直接汇聚到 merge_retrieved_info_node
    graph.add_edge("recall_column_node", "merge_retrieved_info_node")
    graph.add_edge("recall_value_node", "merge_retrieved_info_node")
    graph.add_edge("recall_metric_node", "merge_retrieved_info_node")

    # 第二部分：并行过滤
    graph.add_edge("merge_retrieved_info_node", "filter_table_node")
    graph.add_edge("merge_retrieved_info_node", "filter_metric_node")

    # 直接汇聚到 add_extra_context_node
    graph.add_edge("filter_table_node", "add_extra_context_node")
    graph.add_edge("filter_metric_node", "add_extra_context_node")

    # 后续流程
    graph.add_edge("add_extra_context_node", "generate_sql_node")
    graph.add_edge("generate_sql_node", "validate_sql_node")

    graph.add_conditional_edges("validate_sql_node", my_router, {
        True: "correct_sql_node",
        False: "execute_sql_node"
    })
    graph.add_edge("correct_sql_node", "execute_sql_node")
    graph.add_edge("execute_sql_node", END)

    return graph.compile()
