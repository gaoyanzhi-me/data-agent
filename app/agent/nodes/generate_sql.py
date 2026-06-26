import json

from langchain_core.messages import SystemMessage
from langgraph.runtime import Runtime

from app.agent.base import QueryBaseNode
from app.agent.context import DataAgentContext
from app.agent.exceptions import LLMError
from app.agent.state import DataAgentState, MetricInfoState, TableInfoState, DateInfoState, DBInfoState
from app.clients.ai_clients import AIClients
from app.core.log import logger
from app.prompt.generate_sql_prompt import GENERATE_SQL_PROMPT


# 生成 SQL
class GenerateSqlNode(QueryBaseNode):
    # 节点名称
    name = "generate_sql_node"

    async def process(self, state: DataAgentState, runtime: Runtime[DataAgentContext]) -> DataAgentState:
        # 获取流对象
        writer = runtime.stream_writer
        # 输出进度信息
        writer({"stage": "生成 SQL"})
        self.log_step("Step1", "获取上下文信息")

        # 获取用户问题提取的关键词
        keywords = state["keywords"]
        # 获取表列表信息
        table_infos: list[TableInfoState] = state["table_infos"]
        # 获取指标列表信息
        metric_infos: list[MetricInfoState] = state["metric_infos"]
        # 获取时间信息
        date_info = state["date_info"]
        # 获取数据库信息
        db_info = state["db_info"]
        # 调用 LLM 生成 SQL
        sql = await self._llm_generate_sql(keywords, table_infos, metric_infos, date_info, db_info)
        logger.info(f"[{self.name}] LLM 生成的 SQL: {sql[:500]}{'...' if len(sql) > 500 else ''}")
        state["sql"] = sql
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

    async def _llm_generate_sql(
            self,
            keywords: list[str],
            table_infos: list[TableInfoState],
            metric_infos: list[MetricInfoState],
            date_info: DateInfoState,
            db_info: DBInfoState,
    ) -> str:
        self.log_step("Step2", "调用 LLM 生成 SQL")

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
        prompt = GENERATE_SQL_PROMPT.format(
            table_infos=table_infos_json,
            metric_infos=metric_infos_json,
            date_info=date_info_json,
            db_info=db_info_json,
            keywords=keywords_json,
        )

        # 5. 调用 LLM 生成 SQL
        try:
            llm_response = await llm_client.ainvoke([
                SystemMessage(content=prompt)
            ])
        except Exception as e:
            logger.error(f"LLM 调用异常: {str(e)}")
            raise LLMError(
                node_name=self.name,
                message=f"LLM 调用生成 SQL 异常: {str(e)}"
            )

        # 6. 清洗输出 —— 去除可能的 markdown 代码块标记和首尾空白
        sql = llm_response.content
        if isinstance(sql, str):
            sql = sql.strip()
            # 移除可能的 Markdown 代码块标记
            if sql.startswith("```"):
                # 找到第一个换行符后的内容
                lines = sql.split("\n", 1)
                if len(lines) > 1:
                    sql = lines[1]
                # 移除结尾的 ```
                if sql.endswith("```"):
                    sql = sql[:-3]
                sql = sql.strip()
        else:
            logger.warning(f"[{self.name}] LLM 返回类型不是字符串: {type(sql)}")
            sql = str(sql).strip()

        return sql


if __name__ == "__main__":
    import asyncio
    from app.agent.context import DataAgentContext


    async def _test():
        state: DataAgentState = {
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
                            "examples": [
                                "8999.0",
                                "6999.0",
                                "125.0",
                                "899.0",
                                "60.0",
                                "1399.0",
                                "40.0",
                                "299.0",
                                "200.0",
                                "9499.0",
                                "35.0",
                                "3200.0",
                                "3200.0",
                                "599.0",
                                "1299.0",
                                "125.0",
                                "5499.0",
                                "899.0",
                                "8999.0",
                                "75.0",
                                "6999.0",
                                "30.0",
                                "899.0",
                                "50.0",
                                "1399.0",
                                "199.0",
                                "87.5",
                                "9499.0",
                                "42.0",
                                "3200.0",
                                "1198.0",
                                "1299.0",
                                "8999.0",
                                "5499.0",
                                "899.0",
                                "8999.0",
                                "100.0",
                                "6999.0",
                                "150.0",
                                "35.0",
                                "40.0",
                                "899.0",
                                "1399.0",
                                "199.0",
                                "9499.0",
                                "60.0",
                                "31.5",
                                "3200.0",
                                "599.0",
                                "1299.0",
                                "5499.0",
                                "100.0",
                                "899.0",
                                "8999.0",
                                "150.0",
                                "6999.0",
                                "50.0",
                                "6999.0",
                                "75.0",
                                "899.0",
                                "1399.0",
                                "398.0",
                                "9499.0",
                                "90.0",
                                "38.5",
                                "3200.0",
                                "599.0",
                                "1299.0",
                                "5499.0",
                                "899.0",
                                "8999.0",
                                "125.0",
                                "70.0",
                                "6999.0",
                                "150.0",
                                "45.0",
                                "50.0",
                                "899.0",
                                "1399.0",
                                "100.0",
                                "199.0",
                                "9499.0",
                                "49.0",
                                "3200.0",
                                "599.0",
                                "100.0",
                                "1299.0",
                                "5499.0",
                                "120.0",
                                "899.0",
                                "8999.0",
                                "175.0",
                                "77.0",
                                "6999.0",
                                "60.0",
                                "90.0",
                                "105.0",
                                "899.0",
                                "1399.0",
                                "1399.0",
                                "597.0",
                                "9499.0",
                                "80.0",
                                "56.0",
                                "3200.0",
                                "1198.0",
                                "250.0",
                                "1299.0",
                                "5499.0",
                                "899.0",
                                "8999.0",
                                "63.0",
                                "100.0",
                                "75.0",
                                "6999.0"
                            ],
                            "description": "订单金额。",
                            "alias": [
                                "销售额",
                                "订单金额",
                                "收入"
                            ]
                        },
                        {
                            "name": "date_id",
                            "type": "int",
                            "role": "foreign_key",
                            "examples": [
                                "20250101",
                                "20250101",
                                "20250102",
                                "20250102",
                                "20250103",
                                "20250103",
                                "20250104",
                                "20250105",
                                "20250105",
                                "20250106",
                                "20250107",
                                "20250108",
                                "20250108",
                                "20250109",
                                "20250110",
                                "20250110",
                                "20250111",
                                "20250112",
                                "20250113",
                                "20250114",
                                "20250115",
                                "20250116",
                                "20250117",
                                "20250118",
                                "20250119",
                                "20250120",
                                "20250120",
                                "20250121",
                                "20250122",
                                "20250123",
                                "20250124",
                                "20250125",
                                "20250125",
                                "20250126",
                                "20250127",
                                "20250128",
                                "20250129",
                                "20250130",
                                "20250130",
                                "20250131",
                                "20250201",
                                "20250202",
                                "20250203",
                                "20250204",
                                "20250205",
                                "20250205",
                                "20250206",
                                "20250207",
                                "20250208",
                                "20250209",
                                "20250210",
                                "20250210",
                                "20250211",
                                "20250212",
                                "20250213",
                                "20250214",
                                "20250215",
                                "20250215",
                                "20250216",
                                "20250217",
                                "20250218",
                                "20250219",
                                "20250220",
                                "20250220",
                                "20250221",
                                "20250222",
                                "20250223",
                                "20250224",
                                "20250225",
                                "20250226",
                                "20250227",
                                "20250228",
                                "20250228",
                                "20250301",
                                "20250301",
                                "20250302",
                                "20250303",
                                "20250304",
                                "20250305",
                                "20250305",
                                "20250306",
                                "20250307",
                                "20250308",
                                "20250309",
                                "20250310",
                                "20250310",
                                "20250311",
                                "20250312",
                                "20250312",
                                "20250313",
                                "20250314",
                                "20250315",
                                "20250315",
                                "20250316",
                                "20250317",
                                "20250318",
                                "20250318",
                                "20250319",
                                "20250320",
                                "20250320",
                                "20250321",
                                "20250322",
                                "20250322",
                                "20250323",
                                "20250324",
                                "20250325",
                                "20250325",
                                "20250326",
                                "20250327",
                                "20250328",
                                "20250329",
                                "20250329",
                                "20250330",
                                "20250330",
                                "20250331"
                            ],
                            "description": "关联时间维度的外键。",
                            "alias": [
                                "日期",
                                "下单日期"
                            ]
                        },
                        {
                            "name": "region_id",
                            "type": "varchar(20)",
                            "role": "foreign_key",
                            "examples": [
                                "R001",
                                "R005",
                                "R002",
                                "R004",
                                "R003",
                                "R005",
                                "R001",
                                "R006",
                                "R002",
                                "R002",
                                "R003",
                                "R001",
                                "R001",
                                "R004",
                                "R005",
                                "R002",
                                "R002",
                                "R006",
                                "R005",
                                "R004",
                                "R001",
                                "R001",
                                "R005",
                                "R002",
                                "R004",
                                "R003",
                                "R001",
                                "R005",
                                "R001",
                                "R006",
                                "R002",
                                "R003",
                                "R003",
                                "R001",
                                "R004",
                                "R005",
                                "R002",
                                "R006",
                                "R004",
                                "R005",
                                "R004",
                                "R001",
                                "R001",
                                "R005",
                                "R002",
                                "R004",
                                "R004",
                                "R003",
                                "R005",
                                "R001",
                                "R006",
                                "R003",
                                "R002",
                                "R003",
                                "R001",
                                "R004",
                                "R005",
                                "R001",
                                "R002",
                                "R006",
                                "R005",
                                "R004",
                                "R001",
                                "R005",
                                "R001",
                                "R005",
                                "R002",
                                "R004",
                                "R003",
                                "R005",
                                "R001",
                                "R006",
                                "R001",
                                "R002",
                                "R006",
                                "R003",
                                "R001",
                                "R004",
                                "R005",
                                "R006",
                                "R002",
                                "R006",
                                "R005",
                                "R004",
                                "R001",
                                "R002",
                                "R001",
                                "R005",
                                "R003",
                                "R002",
                                "R004",
                                "R003",
                                "R005",
                                "R005",
                                "R001",
                                "R006",
                                "R005",
                                "R002",
                                "R003",
                                "R003",
                                "R001",
                                "R004",
                                "R004",
                                "R005",
                                "R002",
                                "R006",
                                "R001",
                                "R005",
                                "R004",
                                "R001",
                                "R001",
                                "R005",
                                "R005",
                                "R004",
                                "R002"
                            ],
                            "description": "关联地区维度的外键。",
                            "alias": [
                                "地区ID",
                                "区域ID"
                            ]
                        }
                    ]
                },
                {
                    "name": "dim_region",
                    "role": "dim",
                    "description": "地区维度表，用于描述订单发生的地理区域信息。",
                    "columns": [
                        {
                            "name": "region_name",
                            "type": "varchar(50)",
                            "role": "dimension",
                            "examples": [
                                "华南",
                                "华东",
                                "西南",
                                "华北",
                                "华东",
                                "华中"
                            ],
                            "description": "订单所属的大区名称，如华东、华南等。",
                            "alias": [
                                "地区",
                                "区域",
                                "大区"
                            ]
                        },
                        {
                            "name": "region_id",
                            "type": "varchar(20)",
                            "role": "primary_key",
                            "examples": [
                                "R001",
                                "R002",
                                "R003",
                                "R004",
                                "R005",
                                "R006"
                            ],
                            "description": "地区唯一标识。",
                            "alias": [
                                "地区ID",
                                "区域ID"
                            ]
                        }
                    ]
                }
            ],
            "metric_infos": [
                {
                    "name": "GMV",
                    "description": "全称Gross Merchandise Value，表示所有订单的成交金额总和。",
                    "relevant_columns": [
                        "fact_order.order_amount"
                    ],
                    "alias": [
                        "成交总额",
                        "订单总额"
                    ]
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
            "sql": "",
        }

        runtime = Runtime[DataAgentContext]()

        node = GenerateSqlNode()
        result = await node(state, runtime)
        print("=== 生成的 SQL ===")
        print(result.get("sql", ""))


    asyncio.run(_test())
