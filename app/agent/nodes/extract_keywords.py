import asyncio

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import PromptTemplate
from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.llm import llm
from app.agent.state import DataAgentState
from app.core.log import logger
from app.prompt.prompt_loader import load_prompt


# 提取关键词
async def extract_keywords(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    # 获取流对象
    writer = runtime.stream_writer
    # 输出进度信息
    writer({"stage": "提取关键字"})
    try:
        query = state["query"]

        # 构建提示词
        prompt = PromptTemplate(
            template=load_prompt("extract_keywords"),
            input_variables=["user_question"]
        )

        # 构建链
        output_parser = JsonOutputParser()
        chain = prompt | llm | output_parser

        # 执行
        result = await chain.ainvoke({"user_question": query})

        # 解析结果（假设返回的是关键词列表）
        if isinstance(result, dict):
            # 如果返回的是字典，提取列表字段
            keywords = result.get("keywords", [])
        elif isinstance(result, list):
            keywords = result
        else:
            keywords = [str(result)]

        # 去重，保留原始查询作为兜底
        keywords = list(set([str(k) for k in keywords if k] + [query]))

        # 记录结果
        logger.info(f"提取关键词完成: {keywords}")

        return {"keywords": keywords}
    except Exception as e:
        logger.error(f"提取关键字异常:{str(e)}")
        raise


if __name__ == "__main__":
    state = {"query": "查询一下2025年销售额前三的地区"}
    runtime = Runtime[DataAgentContext]()
    asyncio.run(extract_keywords(state, runtime))
