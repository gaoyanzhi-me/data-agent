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
from app.models.qdrant.column_info_qdrant import ColumnInfoQdrant
from app.prompt.column_recall_prompt import EXTRACT_COLUMN_RECALL_KEYWORDS_SYSTEM, EXTRACT_COLUMN_RECALL_KEYWORDS_USER
from app.repositories.qdrant.column_qdrant_repository import ColumnQdrantRepository
from app.utils.llm_content_json_clean import clean_llm_content, deduplicate_keywords


# 召回字段信息
class RecallColumnNode(QueryBaseNode):
    # 节点名称
    name = "recall_column"

    async def process(self, state: DataAgentState,
                      runtime: Runtime[DataAgentContext]) -> dict:
        # 获取流对象
        writer = runtime.stream_writer
        # 输出进度信息
        writer({"stage": "召回字段信息"})
        self.log_step("Step1", "提取信息")
        # 校验 runtime.context
        if runtime.context is None:
            raise LLMError(node_name=self.name, message="runtime.context 未初始化")
        # 获取向量转换对象
        embedding_client = runtime.context.get("embedding_client")
        if not embedding_client:
            raise LLMError(node_name=self.name, message="runtime.context 中缺少 embedding_client")
        # 获取字段向量召回repository
        column_qdrant_repository = runtime.context.get("column_qdrant_repository")
        if not column_qdrant_repository:
            raise LLMError(node_name=self.name, message="runtime.context 中缺少 column_qdrant_repository")
        # 获取用户问题
        query = state["query"]
        # 获取提取的关键字
        keywords = state["keywords"]

        # 扩展关键字
        expanded_keywords = await self._expand_keywords(query, keywords)

        logger.info(f"扩展后的关键字: {expanded_keywords}")
        # 召回字段信息列表
        recall_columns = await self._recall_columns(expanded_keywords, embedding_client, column_qdrant_repository)

        return {"recall_columns": recall_columns}

    async def _expand_keywords(self, query: str, original_keywords: List[str]) -> List[str]:
        self.log_step("Step2", "扩展关键字")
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
        user_prompt = EXTRACT_COLUMN_RECALL_KEYWORDS_USER.format(user_question=query)
        system_prompt = EXTRACT_COLUMN_RECALL_KEYWORDS_SYSTEM
        # 3. 调用 LLM 进行关键字提取
        try:
            llm_response = await llm_client.ainvoke([
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_prompt)
            ])
        except Exception as e:
            logger.error(f"LLM调用异常:{str(e)}")
            raise LLMError(
                node_name=self.name,
                message=f"LLM调用提取关键词异常:{str(e)}"
            )

        # 4. 清洗解析结果并返回
        content = llm_response.content
        # 结果清洗
        keywords = clean_llm_content(content)
        # 去重、去空、补充原始关键字
        keywords = deduplicate_keywords(keywords, original_keywords)

        return keywords

    async def _recall_columns(self, keywords: List[str],
                              embedding_client: HuggingFaceEndpointEmbeddings,
                              column_qdrant_repository: ColumnQdrantRepository
                              ) -> List[ColumnInfoQdrant]:
        self.log_step("Step5", "召回字段信息")
        # 1. 定义字典去重字段对象
        recall_columns_map: dict[str, ColumnInfoQdrant] = {}

        # 2.召回字段
        for keyword in keywords:
            # 2.1 转换向量
            embeddings = await embedding_client.aembed_query(keyword)
            # 2.2 根据向量查询qdrant
            payloads: list[ColumnInfoQdrant] = await column_qdrant_repository.search(embeddings)
            # 2.3 收集返回结果去重处理
            for payload in payloads:
                # 获取id
                column_id = payload["id"]
                # 判断
                if column_id not in recall_columns_map:
                    recall_columns_map[column_id] = payload

        # 获取去重的字段列表
        recall_columns: list[ColumnInfoQdrant] = list(recall_columns_map.values())

        return recall_columns


if __name__ == "__main__":
    from app.clients.embedding_client_manager import embedding_manager
    from app.clients.qdrant_client_manager import qdrant_client_manager
    from app.repositories.qdrant.column_qdrant_repository import ColumnQdrantRepository


    async def _test():
        # 初始化真实客户端（连接 Qdrant + Embedding 服务）
        qdrant_client_manager.init()
        embedding_manager.init()

        state = {"error": "", "query": "查询一下2025年销售额前三的地区", "keywords": [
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
        ], "recall_columns": [], "recall_metric": [], "recall_values": [], "table_infos": [], "metric_infos": [],
                 "date_info": {
                     "date": "",
                     "weekday": "",
                     "quarter": ""
                 }, "db_info": {
                "version": "",
                "dialect": ""
            }, "sql": ""}
        runtime = Runtime[DataAgentContext](
            context=DataAgentContext(
                embedding_client=embedding_manager.client,
                column_qdrant_repository=ColumnQdrantRepository(qdrant_client_manager.client),
                metric_qdrant_repository=None,
                value_es_repository=None,
                meta_mysql_repository=None,
                dw_mysql_repository=None,
            )
        )
        node = RecallColumnNode()
        result = await node(state, runtime)
        print(json.dumps(result, indent=4, ensure_ascii=False))

        await qdrant_client_manager.close()


    asyncio.run(_test())
