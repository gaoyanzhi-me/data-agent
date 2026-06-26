import asyncio
import json
from typing import List

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.runtime import Runtime

from app.agent.base import QueryBaseNode
from app.agent.context import DataAgentContext
from app.agent.exceptions import LLMError
from app.agent.state import DataAgentState
from app.clients.ai_clients import AIClients
from app.core.log import logger
from app.models.es.value_info_es import ValueInfoEs
from app.prompt.value_recall_prompt import EXTRACT_VALUE_RECALL_KEYWORDS_SYSTEM, EXTRACT_VALUE_RECALL_KEYWORDS_USER
from app.repositories.es.value_es_repository import ValueESRepository
from app.utils.llm_content_json_clean import clean_llm_content, deduplicate_keywords


# 召回ES值信息
class RecallValueNode(QueryBaseNode):
    # 节点名称
    name = "recall_value_node"

    async def process(self, state: DataAgentState,
                      runtime: Runtime[DataAgentContext]) -> dict:
        # 输出进度信息
        writer = runtime.stream_writer
        writer({"stage": "召回ES值信息"})
        self.log_step("Step1", "提取信息")
        # 获取用户问题
        query = state["query"]
        # 获取提取的关键字
        keywords = state["keywords"]
        # 获取repository
        value_es_repository = runtime.context.get("value_es_repository")
        # 提取值信息关键字
        value_keywords = await self._value_keywords(query, keywords)
        logger.info(f"提取到的取值关键字: {value_keywords}")
        # 召回值信息列表
        recall_values = await self._recall_values(value_keywords, value_es_repository)

        return {"recall_value_keywords": value_keywords, "recall_values": recall_values}

    async def _value_keywords(self, query: str, original_keywords: List[str]) -> List[str]:
        self.log_step("Step2", "提取取值关键字")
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
        user_prompt = EXTRACT_VALUE_RECALL_KEYWORDS_USER.format(user_question=query)
        system_prompt = EXTRACT_VALUE_RECALL_KEYWORDS_SYSTEM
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
                message=f"LLM调用提取取值关键词异常:{str(e)}"
            )

        # 4. 清洗解析结果并返回
        content = llm_response.content
        # 结果清洗
        keywords = clean_llm_content(content)
        # 去重、去空
        keywords = deduplicate_keywords(keywords, original_keywords)

        return keywords

    async def _recall_values(self, value_keywords: List[str],
                             value_es_repository: ValueESRepository
                             ) -> List[ValueInfoEs]:
        self.log_step("Step3", "召回值信息列表")
        # 定义map去重收集取值结果
        value_maps: dict[str, ValueInfoEs] = {}

        # 遍历关键字，逐一召回字段取值
        for keyword in value_keywords:
            # 根据关键字查询ES字段取值
            values: list[ValueInfoEs] = await value_es_repository.search_value(keyword)
            # 处理返回结果，按id去重
            for value in values:
                value_id = value["id"]
                if value_id not in value_maps:
                    value_maps[value_id] = value

        # 转换结果结构
        recall_values: list[ValueInfoEs] = list(value_maps.values())
        return recall_values


if __name__ == "__main__":
    from app.clients.es_client_manager import es_client_manager
    from app.repositories.es.value_es_repository import ValueESRepository


    async def _test():
        # 初始化真实客户端（连接 Elasticsearch 服务）
        es_client_manager.init()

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

        from app.agent.context import DataAgentContext
        from langgraph.runtime import Runtime

        runtime = Runtime[DataAgentContext](
            context=DataAgentContext(
                embedding_client=None,
                column_qdrant_repository=None,
                metric_qdrant_repository=None,
                value_es_repository=ValueESRepository(es_client_manager.client),
                meta_mysql_repository=None,
                dw_mysql_repository=None,
            )
        )
        node = RecallValueNode()
        result = await node(state, runtime)
        print(json.dumps(result, indent=4, ensure_ascii=False))

        await es_client_manager.close()


    asyncio.run(_test())
