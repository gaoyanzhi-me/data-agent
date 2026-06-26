import json

from langchain_core.messages import SystemMessage
from langgraph.runtime import Runtime

from app.agent.base import QueryBaseNode
from app.agent.context import DataAgentContext
from app.agent.exceptions import LLMError
from app.agent.state import DataAgentState, MetricInfoState, TableInfoState, DateInfoState, DBInfoState
from app.clients.ai_clients import AIClients
from app.core.log import logger
from app.prompt.correct_sql_prompt import CORRECT_SQL_PROMPT


# 修正sql
class CorrectSqlNode(QueryBaseNode):
    # 节点名称
    name = "correct_sql_node"

    async def process(self, state: DataAgentState, runtime: Runtime[DataAgentContext]) -> DataAgentState:
        # 获取流对象
        writer = runtime.stream_writer
        # 输出进度信息
        writer({"stage": "校正 SQL"})
        self.log_step("Step1", "获取上下文信息")

        # 获取用户问题提取的关键词
        keywords = state["keywords"]
        # 获取待纠正的 sql
        sql = state["sql"]
        # 获取异常信息
        error = state["error"]
        # 获取表列表信息
        table_infos: list[TableInfoState] = state["table_infos"]
        # 获取指标列表信息
        metric_infos: list[MetricInfoState] = state["metric_infos"]
        # 获取时间信息
        date_info = state["date_info"]
        # 获取数据库信息
        db_info = state["db_info"]

        # 调用 LLM 修正 SQL
        corrected_sql = await self._llm_correct_sql(
            keywords, sql, error, table_infos, metric_infos, date_info, db_info
        )
        logger.info(f"[{self.name}] LLM 修正后的 SQL: {corrected_sql[:500]}{'...' if len(corrected_sql) > 500 else ''}")
        state["sql"] = corrected_sql
        return state

    @staticmethod
    def _format_table_infos_for_prompt(table_infos: list[TableInfoState]) -> str:
        """
        将 TableInfoState 列表转换为 prompt 所需的 JSON 格式
        保留 description / alias / role / type，剔除 examples 以节省 token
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

    @staticmethod
    def _format_metric_infos_for_prompt(metric_infos: list[MetricInfoState]) -> str:
        """
        将 MetricInfoState 列表转换为 prompt 所需的 JSON 格式
        保留 name / description / alias / relevant_columns
        """
        result = []
        for metric in metric_infos:
            result.append({
                "name": metric.get("name", ""),
                "description": metric.get("description", ""),
                "alias": metric.get("alias", []),
                "relevant_columns": metric.get("relevant_columns", []),
            })
        return json.dumps(result, ensure_ascii=False, indent=2)

    async def _llm_correct_sql(
            self,
            keywords: list[str],
            sql: str,
            error: str,
            table_infos: list[TableInfoState],
            metric_infos: list[MetricInfoState],
            date_info: DateInfoState,
            db_info: DBInfoState,
    ) -> str:
        self.log_step("Step2", "调用 LLM 修正 SQL")

        # 1. 获取 LLM 客户端（文本模式，SQL 是纯文本输出，不需要 JSON 格式）
        try:
            llm_client = AIClients.get_llm_client(response_format=False)
        except Exception as e:
            logger.error(f"获取 LLM 客户端异常: {str(e)}")
            raise LLMError(
                node_name=self.name,
                message=f"获取 LLM 客户端异常: {str(e)}"
            )

        # 2. 将 table_infos 和 metric_infos 转换为 prompt 所需的 JSON 格式
        table_infos_json = self._format_table_infos_for_prompt(table_infos)
        metric_infos_json = self._format_metric_infos_for_prompt(metric_infos)

        # 3. 格式化 date_info、db_info 和 keywords 为 JSON
        date_info_json = json.dumps(date_info, ensure_ascii=False, indent=2)
        db_info_json = json.dumps(db_info, ensure_ascii=False, indent=2)
        keywords_json = json.dumps(keywords, ensure_ascii=False)

        # 4. 构建单 System Prompt（上下文数据直接嵌入）
        prompt = CORRECT_SQL_PROMPT.format(
            table_infos=table_infos_json,
            metric_infos=metric_infos_json,
            date_info=date_info_json,
            db_info=db_info_json,
            keywords=keywords_json,
            sql=sql,
            error=error,
        )

        # 5. 调用 LLM 修正 SQL
        try:
            llm_response = await llm_client.ainvoke([
                SystemMessage(content=prompt)
            ])
        except Exception as e:
            logger.error(f"LLM 调用异常: {str(e)}")
            raise LLMError(
                node_name=self.name,
                message=f"LLM 调用修正 SQL 异常: {str(e)}"
            )

        # 6. 清洗输出 —— 去除可能的 markdown 代码块标记和首尾空白
        corrected_sql = llm_response.content
        if isinstance(corrected_sql, str):
            corrected_sql = corrected_sql.strip()
            # 移除可能的 Markdown 代码块标记
            if corrected_sql.startswith("```"):
                # 找到第一个换行符后的内容
                lines = corrected_sql.split("\n", 1)
                if len(lines) > 1:
                    corrected_sql = lines[1]
                # 移除结尾的 ```
                if corrected_sql.endswith("```"):
                    corrected_sql = corrected_sql[:-3]
                corrected_sql = corrected_sql.strip()
        else:
            logger.warning(f"[{self.name}] LLM 返回类型不是字符串: {type(corrected_sql)}")
            corrected_sql = str(corrected_sql).strip()

        return corrected_sql


if __name__ == "__main__":
    import asyncio
    from app.agent.context import DataAgentContext


    async def _test():
        state: DataAgentState = {
            "error": "Unknown column 'order_amount1' in 'field list'",
            "query": "查询一下2025年销售额前三的地区",
            "keywords": [
                "销售额",
                "地区",
                "2025年",
                "前三",
                "GMV",
                "成交额",
                "排名"
            ],
            "recall_column_keywords": [],
            "recall_columns": [],
            "recall_metric_keywords": [],
            "recall_metric": [],
            "recall_value_keywords": [],
            "recall_values": [],
            "table_infos": [
                {
                    "name": "fact_order",
                    "role": "fact",
                    "description": "订单事实表，记录订单数量和金额等核心指标。",
                    "columns": [
                        {
                            "name": "order_amount",
                            "type": "float",
                            "role": "measure",
                            "description": "订单金额。",
                            "alias": ["销售额", "订单金额", "收入"]
                        },
                        {
                            "name": "region_id",
                            "type": "varchar(20)",
                            "role": "foreign_key",
                            "description": "关联地区维度的外键。",
                            "alias": ["地区ID", "区域ID"]
                        }
                    ]
                },
                {
                    "name": "dim_region",
                    "role": "dim",
                    "description": "地区维度表，用于描述订单发生的地理区域信息。",
                    "columns": [
                        {
                            "name": "region_id",
                            "type": "varchar(20)",
                            "role": "primary_key",
                            "description": "地区唯一标识。",
                            "alias": ["地区ID", "区域ID"]
                        },
                        {
                            "name": "region_name",
                            "type": "varchar(50)",
                            "role": "dimension",
                            "description": "订单所属的大区名称，如华东、华南等。",
                            "alias": ["地区", "区域", "大区"]
                        }
                    ]
                }
            ],
            "metric_infos": [
                {
                    "name": "GMV",
                    "description": "全称Gross Merchandise Value，表示所有订单的成交金额总和。",
                    "relevant_columns": ["fact_order.order_amount"],
                    "alias": ["成交总额", "订单总额"]
                }
            ],
            "date_info": {
                "date": "2026-06-26",
                "weekday": "Friday",
                "quarter": "Q2"
            },
            "db_info": {
                "version": "8.0.46",
                "dialect": "mysql"
            },
            "sql": "SELECT r.region_name AS 地区, SUM(o.order_amount1) AS 销售额 FROM fact_order o JOIN dim_region r ON o.region_id = r.region_id WHERE o.date_id BETWEEN 20250101 AND 20251231 GROUP BY r.region_name ORDER BY 销售额 DESC LIMIT 3",
        }

        runtime = Runtime[DataAgentContext]()

        node = CorrectSqlNode()
        result = await node(state, runtime)
        print("=== 修正后的 SQL ===")
        print(result.get("sql", ""))


    asyncio.run(_test())
