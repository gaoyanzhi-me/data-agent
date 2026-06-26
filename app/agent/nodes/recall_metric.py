import asyncio
import json
from typing import List

from langchain_core.messages import SystemMessage, HumanMessage
from langchain_huggingface import HuggingFaceEndpointEmbeddings
from langgraph.runtime import Runtime

from app.agent.base import QueryBaseNode
from app.agent.context import DataAgentContext
from app.agent.exceptions import LLMError
from app.agent.state import DataAgentState
from app.clients.ai_clients import AIClients
from app.core.log import logger
from app.models.qdrant.metric_info_qdrant import MetricInfoQdrant
from app.prompt.metric_recall_prompt import EXTRACT_METRIC_RECALL_KEYWORDS_SYSTEM, EXTRACT_METRIC_RECALL_KEYWORDS_USER
from app.repositories.qdrant.metric_qdrant_repository import MetricQdrantRepository
from app.utils.llm_content_json_clean import clean_llm_content, deduplicate_keywords


# 召回指标信息
class RecallMetricNode(QueryBaseNode):
    # 节点名称
    name = "recall_metric_node"

    async def process(self, state: DataAgentState,
                      runtime: Runtime[DataAgentContext]) -> dict:
        # 输出进度信息
        writer = runtime.stream_writer
        writer({"stage": "召回指标信息"})
        self.log_step("Step1", "提取信息")
        # 获取用户问题
        query = state["query"]
        # 获取提取的关键字
        keywords = state["keywords"]
        # 获取向量转换对象
        embedding_client = runtime.context.get("embedding_client")
        # 获取指标向量召回repository
        metric_qdrant_repository = runtime.context.get("metric_qdrant_repository")

        # 提取指标关键字(合并了上节点提取的关键词)
        metric_keywords = await self._metric_keywords(query, keywords)
        logger.info(f"提取到的指标关键字: {metric_keywords}")
        # 召回指标信息列表
        recall_metric = await self._recall_metric(metric_keywords, embedding_client, metric_qdrant_repository)

        return {"recall_metric_keywords": metric_keywords, "recall_metric": recall_metric}

    async def _metric_keywords(self, query: str, original_keywords: List[str]) -> List[str]:
        self.log_step("Step2", "提取指标关键字")
        # 1. 获取 llm 客户端（JSON 模式）
        try:
            llm_client = AIClients.get_llm_client(True)
        except Exception as e:
            logger.error(f"获取llm客户端异常:{str(e)}")
            raise LLMError(
                node_name=self.name,
                message=f"获取llm客户端异常:{str(e)}"
            )

        # 2. 构建 System / User 双消息提示词
        user_prompt = EXTRACT_METRIC_RECALL_KEYWORDS_USER.format(user_question=query)
        system_prompt = EXTRACT_METRIC_RECALL_KEYWORDS_SYSTEM
        # 3. 调用 LLM 进行指标关键字提取
        try:
            llm_response = await llm_client.ainvoke([
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_prompt)
            ])
        except Exception as e:
            logger.error(f"LLM调用异常:{str(e)}")
            raise LLMError(
                node_name=self.name,
                message=f"LLM调用提取指标关键词异常:{str(e)}"
            )

        # 4. 清洗解析结果并返回
        content = llm_response.content
        # 结果清洗
        keywords = clean_llm_content(content)
        # 去重、去空
        keywords = deduplicate_keywords(keywords, original_keywords)

        return keywords

    async def _recall_metric(self, keywords: List[str],
                             embedding_client: HuggingFaceEndpointEmbeddings,
                             metric_qdrant_repository: MetricQdrantRepository
                             ) -> List[MetricInfoQdrant]:
        self.log_step("Step5", "从qdrant中召回指标信息列表")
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


if __name__ == "__main__":
    from app.clients.embedding_client_manager import embedding_manager
    from app.clients.qdrant_client_manager import qdrant_client_manager
    from app.repositories.qdrant.metric_qdrant_repository import MetricQdrantRepository


    async def _test():
        # 初始化真实客户端（连接 Qdrant + Embedding 服务）
        qdrant_client_manager.init()
        embedding_manager.init()

        state = {
            "error": "",
            "query": "查询一下2025年销售额前三的地区",
            "keywords": [
                "销售额",
                "地区",
                "2025年",
                "前三",
                "查询",
                "GMV",
                "成交额",
                "区域",
                "排名",
                "查询一下2025年销售额前三的地区"
            ],
            "recall_columns": [],
            "recall_metric": [],
            "recall_values": [],
            "table_infos": [],
            "metric_infos": [],
            "date_info": {
                "date": "",
                "weekday": "",
                "quarter": ""
            },
            "db_info": {
                "version": "",
                "dialect": ""
            },
            "sql": ""
        }
        runtime = Runtime[DataAgentContext](
            context=DataAgentContext(
                embedding_client=embedding_manager.client,
                column_qdrant_repository=None,
                metric_qdrant_repository=MetricQdrantRepository(qdrant_client_manager.client),
                value_es_repository=None,
                meta_mysql_repository=None,
                dw_mysql_repository=None,
            )
        )
        node = RecallMetricNode()
        result = await node(state, runtime)
        print(json.dumps(result, indent=4, ensure_ascii=False))

        await qdrant_client_manager.close()


    asyncio.run(_test())
