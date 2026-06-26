from langgraph.graph import StateGraph, START, END

from app.agent.context import DataAgentContext
from app.agent.nodes.add_extra_context import AddExtraContextNode
from app.agent.nodes.correct_sql import correct_sql
from app.agent.nodes.execute_sql import execute_sql
from app.agent.nodes.extract_keywords import ExtractKeywordsNode
from app.agent.nodes.filter_metric import FilterMetricNode
from app.agent.nodes.filter_table import FilterTableNode
from app.agent.nodes.generate_sql import GenerateSqlNode
from app.agent.nodes.merge_retrieved_info import MergeRetrievedInfoNode
from app.agent.nodes.recall_column import RecallColumnNode
from app.agent.nodes.recall_metric import RecallMetricNode
from app.agent.nodes.recall_value import RecallValueNode
from app.agent.nodes.validate_sql import validate_sql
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
    graph.add_node("extract_keywords", ExtractKeywordsNode())
    graph.add_node("recall_column", RecallColumnNode())
    graph.add_node("recall_value", RecallValueNode())
    graph.add_node("recall_metric", RecallMetricNode())
    graph.add_node("merge_retrieved_info", MergeRetrievedInfoNode())
    graph.add_node("filter_table", FilterTableNode())
    graph.add_node("filter_metric", FilterMetricNode())
    graph.add_node("add_extra_context", AddExtraContextNode())
    graph.add_node("generate_sql", GenerateSqlNode())
    graph.add_node("validate_sql", validate_sql)
    graph.add_node("correct_sql", correct_sql)
    graph.add_node("execute_sql", execute_sql)

    # 添加边 - 第一部分：并行召回
    graph.add_edge(START, "extract_keywords")

    # 直接从 extract_keywords 分叉，实现并行
    graph.add_edge("extract_keywords", "recall_column")
    graph.add_edge("extract_keywords", "recall_value")
    graph.add_edge("extract_keywords", "recall_metric")

    # 直接汇聚到 merge_retrieved_info
    graph.add_edge("recall_column", "merge_retrieved_info")
    graph.add_edge("recall_value", "merge_retrieved_info")
    graph.add_edge("recall_metric", "merge_retrieved_info")

    # 第二部分：并行过滤
    graph.add_edge("merge_retrieved_info", "filter_table")
    graph.add_edge("merge_retrieved_info", "filter_metric")

    # 直接汇聚到 add_extra_context
    graph.add_edge("filter_table", "add_extra_context")
    graph.add_edge("filter_metric", "add_extra_context")

    # 后续流程
    graph.add_edge("add_extra_context", "generate_sql")
    graph.add_edge("generate_sql", "validate_sql")

    graph.add_conditional_edges("validate_sql", my_router, {
        True: "correct_sql",
        False: "execute_sql"
    })
    graph.add_edge("correct_sql", "execute_sql")
    graph.add_edge("execute_sql", END)

    return graph.compile()
