import json
from typing import List, Dict

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.runtime import Runtime

from app.agent.base import QueryBaseNode
from app.agent.context import DataAgentContext
from app.agent.exceptions import LLMError
from app.agent.state import DataAgentState, TableInfoState
from app.clients.ai_clients import AIClients
from app.core.log import logger
from app.prompt.filter_table_info_prompt import FILTER_TABLE_INFO_SYSTEM, FILTER_TABLE_INFO_USER


# 过滤表信息
class FilterTable(QueryBaseNode):
    # 节点名称
    name = "filter_table"

    async def process(self, state: DataAgentState, runtime: Runtime[DataAgentContext]) -> dict:
        # 获取流对象
        writer = runtime.stream_writer
        # 输出进度信息
        writer({"stage": "过滤表信息"})
        self.log_step("Step1", "获取信息")
        # 获取用户的问题
        query = state["query"]
        # 获取表信息列表
        table_infos: list[TableInfoState] = state["table_infos"]

        # 输入校验：table_infos 为空时直接返回
        if not table_infos:
            logger.warning(f"[{self.name}] 候选表信息为空，跳过过滤")
            return {"table_infos": []}

        # 调用模型，返回与业务相关的表信息
        table_json = await self._llm_filter_table(query, table_infos)
        logger.info(f"LLM返回的与业务相关的表信息: {table_json}")

        # 循环遍历合并表信息，根据业务相关结果，剔除信息
        table_infos = self._filter_table_infos(table_json, table_infos)
        return {"table_infos": table_infos}

    # ------------------------------------------------------------------
    # 将 TableInfoState 列表转换为 prompt 所需的 JSON 格式
    # 保留 description / alias / role / type，剔除 examples 以节省 token
    # ------------------------------------------------------------------
    @staticmethod
    def _format_table_infos_for_prompt(table_infos: list[TableInfoState]) -> str:
        """将 table_infos 转换为 prompt 期望的 JSON 格式。

        每张表输出:
          {"表名": {"role": "...", "description": "...",
                    "columns": {"字段名": {"type": "...", "role": "...",
                                          "description": "...", "alias": [...]}}}}

        examples 数组冗长且对 LLM 表剪裁的增量信息有限，不传入 prompt。
        """
        result = {}
        for table in table_infos:
            cols = {}
            for col in table["columns"]:
                cols[col["name"]] = {
                    "type": col.get("type", ""),
                    "role": col.get("role", ""),
                    "description": col.get("description", ""),
                    "alias": col.get("alias", []),
                }
            result[table["name"]] = {
                "role": table.get("role", ""),
                "description": table.get("description", ""),
                "columns": cols,
            }
        return json.dumps(result, ensure_ascii=False, indent=2)

    async def _llm_filter_table(self, query: str, table_infos: list[TableInfoState]) -> Dict[str, List[str]]:
        self.log_step("Step2", "获取与业务相关的表信息")

        # 1. 获取 llm 客户端（JSON 模式）
        try:
            llm_client = AIClients.get_llm_client(True)
        except Exception as e:
            logger.error(f"获取llm客户端异常:{str(e)}")
            raise LLMError(
                node_name=self.name,
                message=f"获取llm客户端异常:{str(e)}"
            )

        # 2. 将 table_infos 转换为 prompt 期望的 JSON 格式，然后构建 System / User 双消息提示词
        system_prompt = FILTER_TABLE_INFO_SYSTEM
        table_infos_json = self._format_table_infos_for_prompt(table_infos)
        user_prompt = FILTER_TABLE_INFO_USER.format(user_question=query, table_infos=table_infos_json)
        # 3. 调用 LLM 进行表信息过滤
        try:
            llm_response = await llm_client.ainvoke([
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_prompt)
            ])
        except Exception as e:
            logger.error(f"LLM调用异常:{str(e)}")
            raise LLMError(
                node_name=self.name,
                message=f"LLM调用过滤表信息异常:{str(e)}"
            )

        # 4. 清洗解析结果并返回
        content = llm_response.content
        if isinstance(content, str):
            content = content.strip()
            try:
                return json.loads(content)
            except json.JSONDecodeError:
                logger.warning(f"LLM返回不是合法JSON: {content[:200]}")
                raise LLMError(
                    node_name=self.name,
                    message="LLM返回不是合法JSON"
                )
        elif isinstance(content, dict):
            return content
        else:
            raise LLMError(
                node_name=self.name,
                message="LLM返回不是合法JSON"
            )

    def _filter_table_infos(self, table_json: Dict[str, List[str]],
                            table_infos: list[TableInfoState]
                            ) -> List[TableInfoState]:
        self.log_step("Step3", "过滤表信息")

        # LLM 返回空对象时告警
        if not table_json:
            logger.warning(f"[{self.name}] LLM 判定所有候选表均与问题无关，table_infos 已清空")

        # 1. 获取与业务相关的表信息
        for table_info in table_infos[:]:
            # 获取表的名称
            table_name = table_info["name"]

            # 判断是否为业务相关
            if table_name not in table_json:
                table_infos.remove(table_info)
            else:
                # 获取模型处理后的字段列表
                result_columns = table_json[table_name]
                # 遍历表的 columns（使用切片避免修改迭代中的列表）
                for column_info in table_info["columns"][:]:
                    # 获取召回的字段名称
                    column_name = column_info["name"]
                    if column_name not in result_columns:
                        table_info["columns"].remove(column_info)

                # 若字段全部被过滤，移除该表（符合 prompt 规则 2）
                if not table_info["columns"]:
                    table_infos.remove(table_info)
                    logger.info(f"[{self.name}] 表 {table_name} 内所有字段均被过滤，移除该表")

        return table_infos
