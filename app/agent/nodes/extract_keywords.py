import asyncio
import json
from typing import List

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.runtime import Runtime

from app.agent.base import QueryBaseNode
from app.agent.context import DataAgentContext
from app.agent.exceptions import StateFieldError, LLMError
from app.agent.state import DataAgentState, get_default_query_state
from app.clients.ai_clients import AIClients
from app.core.log import logger
from app.prompt.extract_keywords_prompt import EXTRACT_KEYWORDS_SYSTEM, EXTRACT_KEYWORDS_USER


class ExtractKeywordsNode(QueryBaseNode):
    name = "extract_keywords"

    async def process(self, state: DataAgentState, runtime: Runtime[DataAgentContext]) -> DataAgentState:
        # 获取流对象
        self.log_step("Step1", "推送当前进度 -> 提取关键字")
        writer = runtime.stream_writer
        # 1.输出进度信息
        writer({"stage": "提取关键字"})
        # 2.校验参数
        query = self._validate_state_params(state)
        # 3.提取关键字
        keywords = await self._extract_keywords(query)
        # 4.更新状态
        state["keywords"] = keywords
        logger.info(f"提取关键字成功：{keywords}")
        return state

    def _validate_state_params(self, state: DataAgentState):
        self.log_step("Step2", "校验参数")
        query = state.get("query")
        if not query:
            raise StateFieldError(
                node_name=self.name,
                field_name="query",
                message="缺少必要参数: query"
            )
        return query

    async def _extract_keywords(self, query: str) -> List[str]:
        self.log_step("Step3", "提取关键字")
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
        user_prompt = EXTRACT_KEYWORDS_USER.format(user_question=query)
        system_prompt = EXTRACT_KEYWORDS_SYSTEM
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
        return self._clean_and_parse_result(content, query)

    def _clean_and_parse_result(self, content, query: str) -> List[str]:
        """清洗并解析 LLM 返回结果，提取关键词列表。

        LangChain 的 ChatOpenAI.invoke() 返回的 AIMessage.content 始终是 str，
        即使设置了 response_format={"type": "json_object"}，LLM 返回合法 JSON 字符串，
        但 LangChain 不会自动 json.loads()，需要手动解析。
        """
        self.log_step("Step4", "清洗与解析 LLM 结果")
        try:
            # 1. 如果是字符串，先尝试 JSON 解析
            if isinstance(content, str):
                content = content.strip()
                try:
                    content = json.loads(content)
                except json.JSONDecodeError:
                    logger.warning(f"LLM返回不是合法JSON，原样使用: {content[:200]}")
                    keywords = [content]
                    return self._finalize_keywords(keywords, query)

            # 2. 解析后的 dict/list 提取 keywords
            if isinstance(content, dict):
                keywords = content.get("keywords", [])
            elif isinstance(content, list):
                keywords = content
            else:
                keywords = [str(content)]
        except Exception as e:
            logger.warning(f"解析LLM结果异常: {e}, 使用原始查询兜底")
            keywords = [query]

        return self._finalize_keywords(keywords, query)

    @staticmethod
    def _finalize_keywords(keywords: List[str], query: str) -> List[str]:
        """去重、去空、补充原始查询。"""
        keywords = list(set(keywords + [query]))
        return [str(k).strip() for k in keywords if k]


if __name__ == "__main__":
    async def _test():
        state = get_default_query_state()
        state["query"] = "查询一下2025年销售额前三的地区"
        runtime = Runtime[DataAgentContext]()
        node = ExtractKeywordsNode()
        result = await node(state, runtime)
        print(json.dumps(result, indent=4, ensure_ascii=False))


    asyncio.run(_test())
