from typing import List

from langchain_huggingface import HuggingFaceEndpointEmbeddings
from langgraph.runtime import Runtime

from app.agent.base import QueryBaseNode
from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState
from app.models.qdrant.metric_info_qdrant import MetricInfoQdrant
from app.repositories.qdrant.metric_qdrant_repository import MetricQdrantRepository


# 召回指标信息
class RecallMetricNode(QueryBaseNode):
    # 节点名称
    name = "recall_metric"

    async def process(self, state: DataAgentState,
                      runtime: Runtime[DataAgentContext]) -> dict:
        # 输出进度信息
        writer = runtime.stream_writer
        writer({"stage": "召回指标信息"})
        self.log_step("Step1", "提取信息")
        # 获取用户问题
        query = state["query"]
        # 获取关键字列表
        keywords = state["keywords"]
        # 获取向量转换对象
        embedding_client = runtime.context["embedding_client"]
        # 获取指标向量召回repository
        metric_qdrant_repository = runtime.context["metric_qdrant_repository"]
        # 召回指标信息列表
        recall_metric = await self._recall_metric(keywords, embedding_client, metric_qdrant_repository)
        return {"recall_metric": recall_metric}

    async def _recall_metric(self, keywords: List[str],
                             embedding_client: HuggingFaceEndpointEmbeddings,
                             metric_qdrant_repository: MetricQdrantRepository
                             ) -> List[MetricInfoQdrant]:
        self.log_step("Step2", "从qdrant中召回指标信息列表")
        # 定义字典处理返回指标
        retrieved_metric_map: dict[str, MetricInfoQdrant] = {}

        # 3.召回指标
        for keyword in keywords:
            # 转换向量
            embedding = await embedding_client.aembed_query(keyword)

            # 根据向量查询qdrant中的指标数据
            payloads: list[MetricInfoQdrant] = await metric_qdrant_repository.search_embedding(embedding)

            # 处理查询结果-去重
            for payload in payloads:
                # 获取指标id
                metric_id = payload["id"]
                # 判断是否已经存在召回指标列表中
                if metric_id not in retrieved_metric_map:
                    # 收集指标
                    retrieved_metric_map[metric_id] = payload

        # 处理返回结果
        recall_metric: list[MetricInfoQdrant] = list(retrieved_metric_map.values())
        return recall_metric
