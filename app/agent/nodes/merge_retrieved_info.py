import asyncio
import json

from langgraph.runtime import Runtime

from app.agent.base import QueryBaseNode
from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState, TableInfoState, MetricInfoState, ColumnInfoState
from app.core.log import logger
from app.models.es.value_info_es import ValueInfoEs
from app.models.mysql.column_info_mysql import ColumnInfoMySQL
from app.models.mysql.table_info_mysql import TableInfoMySQL
from app.models.qdrant.column_info_qdrant import ColumnInfoQdrant
from app.models.qdrant.metric_info_qdrant import MetricInfoQdrant
from app.repositories.mysql.meta_mysql_repository import MetaMysqlRepository


# 合并召回信息
class MergeRetrievedInfoNode(QueryBaseNode):
    # 节点名称
    name = "merge_retrieved_info"

    async def process(self, state: DataAgentState,
                      runtime: Runtime[DataAgentContext]) -> DataAgentState:
        # 获取流对象
        writer = runtime.stream_writer
        # 输出进度信息
        writer({"stage": "合并召回信息"})
        self.log_step("Step1", "构建字段映射")

        # 获取召回的字段/指标/取值信息
        recall_columns: list[ColumnInfoQdrant] = state["recall_columns"]
        recall_metrics: list[MetricInfoQdrant] = state["recall_metric"]
        recall_values: list[ValueInfoEs] = state["recall_values"]

        # 获取 repository
        meta_mysql_repository = runtime.context["meta_mysql_repository"]

        # 构建初始字段映射
        retrieved_column_maps = self._build_column_maps(recall_columns)

        # 1. 根据召回指标补充关联字段
        await self._supplement_columns_from_metrics(retrieved_column_maps, recall_metrics, meta_mysql_repository)

        # 2. 根据召回取值补充关联字段及示例值
        await self._supplement_columns_from_values(retrieved_column_maps, recall_values, meta_mysql_repository)

        # 3. 按表分组
        retrieved_table_maps = self._group_columns_by_table(retrieved_column_maps)

        # 4. 补充主外键并构建表信息
        self.log_step("Step4", "补充主外键并构建表信息")
        table_infos = await self._build_table_infos(retrieved_table_maps, meta_mysql_repository)
        logger.info(f"合并召回表信息成功：{len(table_infos)} 张表")

        # 5. 转换指标信息
        self.log_step("Step5", "转换指标信息")
        metric_infos: list[MetricInfoState] = [
            self._convert_metric_info_from_qdrant_to_state(recall_metric) for recall_metric in recall_metrics
        ]
        logger.info(f"合并召回指标信息成功: {len(metric_infos)} 个指标")

        # 6. 填充 state
        state["table_infos"] = table_infos
        state["metric_infos"] = metric_infos
        return state

    @staticmethod
    def _build_column_maps(recall_columns: list[ColumnInfoQdrant]) -> dict[str, ColumnInfoQdrant]:
        """构建召回字段的 ID → 对象映射。"""
        return {column["id"]: column for column in recall_columns}

    async def _supplement_columns_from_metrics(
            self,
            retrieved_column_maps: dict[str, ColumnInfoQdrant],
            recall_metrics: list[MetricInfoQdrant],
            meta_mysql_repository: MetaMysqlRepository,
    ) -> None:
        """根据召回指标关联的字段，补充缺失的字段信息。"""
        self.log_step("Step2", "从指标补充关联字段")
        for recall_metric in recall_metrics:
            for relevant_column in recall_metric["relevant_columns"]:
                if relevant_column not in retrieved_column_maps:
                    column_info_mysql: ColumnInfoMySQL = await meta_mysql_repository.get_column_info_by_id(
                        relevant_column
                    )
                    retrieved_column_maps[relevant_column] = self._convert_column_info_from_mysql_to_qdrant(
                        column_info_mysql
                    )

    async def _supplement_columns_from_values(
            self,
            retrieved_column_maps: dict[str, ColumnInfoQdrant],
            recall_values: list[ValueInfoEs],
            meta_mysql_repository: MetaMysqlRepository,
    ) -> None:
        """根据召回取值补充缺失的字段信息，并将取值追加到字段的 examples 中。"""
        self.log_step("Step3", "从取值补充关联字段及示例")
        for recall_value in recall_values:
            column_id = recall_value["column_id"]
            column_value = recall_value["value"]

            # 补充缺失字段
            if column_id not in retrieved_column_maps:
                column_info_mysql: ColumnInfoMySQL = await meta_mysql_repository.get_column_info_by_id(column_id)
                retrieved_column_maps[column_id] = self._convert_column_info_from_mysql_to_qdrant(column_info_mysql)

            # 将取值追加到字段的 examples（去重）
            if column_value not in retrieved_column_maps[column_id]["examples"]:
                retrieved_column_maps[column_id]["examples"].append(column_value)

    @staticmethod
    def _group_columns_by_table(
            retrieved_column_maps: dict[str, ColumnInfoQdrant],
    ) -> dict[str, list[ColumnInfoQdrant]]:
        """将字段按表 ID 分组。

        输入: {字段ID: 字段对象, ...}
        输出: {表ID: [字段对象, ...], ...}
        """
        table_maps: dict[str, list[ColumnInfoQdrant]] = {}
        for column_info in retrieved_column_maps.values():
            table_id = column_info["table_id"]
            if table_id not in table_maps:
                table_maps[table_id] = []
            table_maps[table_id].append(column_info)
        return table_maps

    async def _build_table_infos(
            self,
            retrieved_table_maps: dict[str, list[ColumnInfoQdrant]],
            meta_mysql_repository: MetaMysqlRepository,
    ) -> list[TableInfoState]:
        """遍历表分组，补充主外键字段，查询表元数据，构建 TableInfoState 列表。"""
        table_infos: list[TableInfoState] = []

        for table_id, columns_list in retrieved_table_maps.items():
            # 查询当前表的所有字段（含主外键）
            column_infos: list[ColumnInfoMySQL] = await meta_mysql_repository.get_column_infos_by_table_id(table_id)

            # 获取当前已有字段 ID 集合
            column_ids: set[str] = {col["id"] for col in columns_list}

            # 补充缺失的主外键字段
            for column_info in column_infos:
                if column_info.id not in column_ids:
                    columns_list.append(self._convert_column_info_from_mysql_to_qdrant(column_info))

            # 查询表信息
            table_info_mysql: TableInfoMySQL = await meta_mysql_repository.get_table_info_by_id(table_id)

            # 转换字段模型
            columns = [self._convert_column_info_from_qdrant_to_state(col) for col in columns_list]

            # 封装表信息
            table_infos.append(TableInfoState(
                name=table_info_mysql.name,
                role=table_info_mysql.role,
                description=table_info_mysql.description,
                columns=columns,
            ))

        return table_infos

    # ── 静态转换方法 ──────────────────────────────────────────

    @staticmethod
    def _convert_column_info_from_qdrant_to_state(column: ColumnInfoQdrant) -> ColumnInfoState:
        return ColumnInfoState(
            name=column['name'],
            type=column['type'],
            role=column["role"],
            examples=column["examples"],
            description=column["description"],
            alias=column["alias"]
        )

    @staticmethod
    def _convert_metric_info_from_qdrant_to_state(recall_metric: MetricInfoQdrant) -> MetricInfoState:
        return MetricInfoState(
            name=recall_metric['name'],
            description=recall_metric["description"],
            relevant_columns=recall_metric["relevant_columns"],
            alias=recall_metric["alias"]
        )

    @staticmethod
    def _convert_column_info_from_mysql_to_qdrant(column_info_mysql: ColumnInfoMySQL) -> ColumnInfoQdrant:
        return ColumnInfoQdrant(
            id=column_info_mysql.id,
            name=column_info_mysql.name,
            description=column_info_mysql.description,
            role=column_info_mysql.role,
            type=column_info_mysql.type,
            examples=column_info_mysql.examples,
            table_id=column_info_mysql.table_id,
            alias=column_info_mysql.alias
        )


if __name__ == "__main__":
    from app.clients.mysql_client_manager import mysql_client_manager_meta
    from app.repositories.mysql.meta_mysql_repository import MetaMysqlRepository


    async def _test():
        async with mysql_client_manager_meta:
            # 使用 async with 管理 session
            async with mysql_client_manager_meta.session_factory() as meta_session:
                meta_mysql_repository = MetaMysqlRepository(meta_session)

                state = {
                    "recall_columns": [
                        {
                            "id": "fact_order.order_amount",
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
                            "alias": [
                                "销售额",
                                "订单金额",
                                "收入"
                            ],
                            "table_id": "fact_order",
                            "description": "订单金额。"
                        },
                        {
                            "id": "fact_order.order_quantity",
                            "name": "order_quantity",
                            "type": "int",
                            "role": "measure",
                            "examples": [
                                "1",
                                "1",
                                "5",
                                "1",
                                "12",
                                "1",
                                "8",
                                "2",
                                "8",
                                "1",
                                "10",
                                "1",
                                "1",
                                "1",
                                "1",
                                "5",
                                "1",
                                "1",
                                "1",
                                "3",
                                "1",
                                "6",
                                "1",
                                "10",
                                "1",
                                "1",
                                "25",
                                "1",
                                "12",
                                "1",
                                "2",
                                "1",
                                "1",
                                "1",
                                "1",
                                "1",
                                "4",
                                "1",
                                "6",
                                "7",
                                "8",
                                "1",
                                "1",
                                "1",
                                "1",
                                "12",
                                "9",
                                "1",
                                "1",
                                "1",
                                "1",
                                "20",
                                "1",
                                "1",
                                "6",
                                "1",
                                "10",
                                "1",
                                "15",
                                "1",
                                "1",
                                "2",
                                "1",
                                "18",
                                "11",
                                "1",
                                "1",
                                "1",
                                "1",
                                "1",
                                "1",
                                "5",
                                "14",
                                "1",
                                "30",
                                "9",
                                "10",
                                "1",
                                "1",
                                "20",
                                "1",
                                "1",
                                "14",
                                "1",
                                "1",
                                "20",
                                "1",
                                "1",
                                "24",
                                "1",
                                "1",
                                "7",
                                "22",
                                "1",
                                "12",
                                "18",
                                "30",
                                "1",
                                "1",
                                "1",
                                "3",
                                "1",
                                "16",
                                "16",
                                "1",
                                "2",
                                "10",
                                "1",
                                "1",
                                "1",
                                "1",
                                "18",
                                "4",
                                "15",
                                "1"
                            ],
                            "alias": [
                                "销量",
                                "购买数量",
                                "件数"
                            ],
                            "table_id": "fact_order",
                            "description": "订单中商品的购买数量。"
                        },
                        {
                            "id": "dim_region.region_name",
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
                            "alias": [
                                "地区",
                                "区域",
                                "大区"
                            ],
                            "table_id": "dim_region",
                            "description": "订单所属的大区名称，如华东、华南等。"
                        },
                        {
                            "id": "dim_region.province",
                            "name": "province",
                            "type": "varchar(50)",
                            "role": "dimension",
                            "examples": [
                                "广东省",
                                "浙江省",
                                "四川省",
                                "北京市",
                                "上海市",
                                "湖北省"
                            ],
                            "alias": [
                                "省份",
                                "省",
                                "所在省份"
                            ],
                            "table_id": "dim_region",
                            "description": "订单所属的省份名称。"
                        },
                        {
                            "id": "dim_region.country",
                            "name": "country",
                            "type": "varchar(50)",
                            "role": "dimension",
                            "examples": [
                                "中国",
                                "中国",
                                "中国",
                                "中国",
                                "中国",
                                "中国"
                            ],
                            "alias": [
                                "国家",
                                "国家名称"
                            ],
                            "table_id": "dim_region",
                            "description": "地区所属国家名称。"
                        },
                        {
                            "id": "dim_date.date_id",
                            "name": "date_id",
                            "type": "int",
                            "role": "primary_key",
                            "examples": [
                                "20250101",
                                "20250102",
                                "20250103",
                                "20250104",
                                "20250105",
                                "20250106",
                                "20250107",
                                "20250108",
                                "20250109",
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
                                "20250121",
                                "20250122",
                                "20250123",
                                "20250124",
                                "20250125",
                                "20250126",
                                "20250127",
                                "20250128",
                                "20250129",
                                "20250130",
                                "20250131",
                                "20250201",
                                "20250202",
                                "20250203",
                                "20250204",
                                "20250205",
                                "20250206",
                                "20250207",
                                "20250208",
                                "20250209",
                                "20250210",
                                "20250211",
                                "20250212",
                                "20250213",
                                "20250214",
                                "20250215",
                                "20250216",
                                "20250217",
                                "20250218",
                                "20250219",
                                "20250220",
                                "20250221",
                                "20250222",
                                "20250223",
                                "20250224",
                                "20250225",
                                "20250226",
                                "20250227",
                                "20250228",
                                "20250301",
                                "20250302",
                                "20250303",
                                "20250304",
                                "20250305",
                                "20250306",
                                "20250307",
                                "20250308",
                                "20250309",
                                "20250310",
                                "20250311",
                                "20250312",
                                "20250313",
                                "20250314",
                                "20250315",
                                "20250316",
                                "20250317",
                                "20250318",
                                "20250319",
                                "20250320",
                                "20250321",
                                "20250322",
                                "20250323",
                                "20250324",
                                "20250325",
                                "20250326",
                                "20250327",
                                "20250328",
                                "20250329",
                                "20250330",
                                "20250331"
                            ],
                            "alias": [
                                "日期ID",
                                "日期"
                            ],
                            "table_id": "dim_date",
                            "description": "日期唯一标识，格式 yyyyMMdd。"
                        },
                        {
                            "id": "fact_order.date_id",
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
                            "alias": [
                                "日期",
                                "下单日期"
                            ],
                            "table_id": "fact_order",
                            "description": "关联时间维度的外键。"
                        },
                        {
                            "id": "dim_date.day",
                            "name": "day",
                            "type": "int",
                            "role": "dimension",
                            "examples": [
                                "1",
                                "2",
                                "3",
                                "4",
                                "5",
                                "6",
                                "7",
                                "8",
                                "9",
                                "10",
                                "11",
                                "12",
                                "13",
                                "14",
                                "15",
                                "16",
                                "17",
                                "18",
                                "19",
                                "20",
                                "21",
                                "22",
                                "23",
                                "24",
                                "25",
                                "26",
                                "27",
                                "28",
                                "29",
                                "30",
                                "31",
                                "1",
                                "2",
                                "3",
                                "4",
                                "5",
                                "6",
                                "7",
                                "8",
                                "9",
                                "10",
                                "11",
                                "12",
                                "13",
                                "14",
                                "15",
                                "16",
                                "17",
                                "18",
                                "19",
                                "20",
                                "21",
                                "22",
                                "23",
                                "24",
                                "25",
                                "26",
                                "27",
                                "28",
                                "1",
                                "2",
                                "3",
                                "4",
                                "5",
                                "6",
                                "7",
                                "8",
                                "9",
                                "10",
                                "11",
                                "12",
                                "13",
                                "14",
                                "15",
                                "16",
                                "17",
                                "18",
                                "19",
                                "20",
                                "21",
                                "22",
                                "23",
                                "24",
                                "25",
                                "26",
                                "27",
                                "28",
                                "29",
                                "30",
                                "31"
                            ],
                            "alias": [
                                "日",
                                "天"
                            ],
                            "table_id": "dim_date",
                            "description": "日。"
                        }
                    ],
                    "recall_metric": [
                        {
                            "id": "GMV",
                            "name": "GMV",
                            "description": "全称Gross Merchandise Value，表示所有订单的成交金额总和。",
                            "relevant_columns": [
                                "fact_order.order_amount"
                            ],
                            "alias": [
                                "成交总额",
                                "订单总额"
                            ]
                        },
                        {
                            "id": "AOV",
                            "name": "AOV",
                            "description": "全称Average Order Value，表示所有订单的成交金额平均值。",
                            "relevant_columns": [
                                "fact_order.order_quantity"
                            ],
                            "alias": [
                                "平均单价",
                                "平均订单金额"
                            ]
                        }
                    ],
                    "recall_values": [
                        {
                            "id": "dim_product.brand.P002",
                            "value": "三星",
                            "type": "varchar(50)",
                            "column_id": "dim_product.brand",
                            "column_name": "brand",
                            "table_id": "dim_product",
                            "table_name": "dim_product"
                        }
                    ],
                    "table_infos": [],
                    "metric_infos": [],
                }
                runtime = Runtime[DataAgentContext](
                    context=DataAgentContext(
                        meta_mysql_repository=meta_mysql_repository,
                    )
                )
                node = MergeRetrievedInfoNode()
                result = await node(state, runtime)
                print(json.dumps(result, indent=4, ensure_ascii=False, default=str))
                # session 在退出 async with 时自动关闭


    asyncio.run(_test())
