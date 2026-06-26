from typing import List

from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.runtime import Runtime

from app.agent.base import QueryBaseNode
from app.agent.context import DataAgentContext
from app.agent.exceptions import LLMError
from app.agent.state import DataAgentState, MetricInfoState
from app.clients.ai_clients import AIClients
from app.core.log import logger
from app.prompt.filter_metric_info_prompt import FILTER_METRIC_INFO_SYSTEM, FILTER_METRIC_INFO_USER


# 过滤指标信息
class FilterMetricNode(QueryBaseNode):
    # 节点名称
    name = "filter_metric_node"

    async def process(self, state: DataAgentState, runtime: Runtime[DataAgentContext]) -> dict:
        # 获取流对象
        writer = runtime.stream_writer
        # 输出进度信息
        writer({"stage": "过滤指标"})
        self.log_step("Step1", "获取信息")
        # 获取上游节点扩展后的关键词列表（关键词已完整覆盖用户问题语义，无需再传原始 query）
        keywords = state["keywords"]
        # 获取指标信息列表
        metric_infos: list[MetricInfoState] = state["metric_infos"]

        # 输入校验：metric_infos 为空时直接返回
        if not metric_infos:
            logger.warning(f"[{self.name}] 候选指标信息为空，跳过过滤")
            return {"metric_infos": []}

        # 调用模型，返回与业务相关的指标信息
        metric_names = await self._llm_filter_metric(keywords, metric_infos)
        logger.info(f"LLM返回的与业务相关的指标信息: {metric_names}")

        # 循环遍历指标信息，根据业务相关结果，将符合条件的放入新列表返回
        metric_infos = self._filter_metric_infos(metric_names, metric_infos)
        return {"metric_infos": metric_infos}

    @staticmethod
    def _format_metric_infos_for_prompt(metric_infos: list[MetricInfoState]) -> str:
        """
        将 MetricInfoState 列表转换为 prompt 所需的 JSON 格式
        保留 name / description / alias，剔除 relevant_columns 以节省 token
        """
        result = []
        for metric in metric_infos:
            result.append({
                "name": metric.get("name", ""),
                "description": metric.get("description", ""),
                "alias": metric.get("alias", []),
            })
        return json.dumps(result, ensure_ascii=False, indent=2)

    async def _llm_filter_metric(self, keywords: list[str], metric_infos: list[MetricInfoState]) -> List[str]:
        self.log_step("Step2", "获取与业务相关的指标信息")

        # 1. 获取 llm 客户端（JSON 模式）
        try:
            llm_client = AIClients.get_llm_client(True)
        except Exception as e:
            logger.error(f"获取llm客户端异常:{str(e)}")
            raise LLMError(
                node_name=self.name,
                message=f"获取llm客户端异常:{str(e)}"
            )

        # 2. 将 metric_infos 转换为 prompt 期望的 JSON 格式，然后构建 System / User 双消息提示词
        metric_infos_json = self._format_metric_infos_for_prompt(metric_infos)

        system_prompt = FILTER_METRIC_INFO_SYSTEM
        user_prompt = FILTER_METRIC_INFO_USER.format(
            keywords=", ".join(keywords),
            metric_infos=metric_infos_json,
        )

        # 3. 调用 LLM 进行指标信息过滤
        try:
            llm_response = await llm_client.ainvoke([
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_prompt)
            ])
        except Exception as e:
            logger.error(f"LLM调用异常:{str(e)}")
            raise LLMError(
                node_name=self.name,
                message=f"LLM调用过滤指标信息异常:{str(e)}"
            )

        # 4. 清洗解析结果并返回指标名称列表
        content = llm_response.content
        if isinstance(content, str):
            content = content.strip()
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError:
                logger.warning(f"LLM返回不是合法JSON: {content[:200]}")
                raise LLMError(
                    node_name=self.name,
                    message="LLM返回不是合法JSON"
                )
        elif isinstance(content, dict):
            parsed = content
        else:
            raise LLMError(
                node_name=self.name,
                message="LLM返回类型不是dict或合法JSON字符串"
            )

        # 从 {"metrics": [...]} 中提取指标名称列表
        if isinstance(parsed, dict):
            return parsed.get("metrics", [])
        elif isinstance(parsed, list):
            # 兼容 LLM 直接返回数组的情况
            return parsed
        else:
            raise LLMError(
                node_name=self.name,
                message="LLM返回格式不符合预期"
            )

    def _filter_metric_infos(self, metric_names: List[str],
                             metric_infos: List[MetricInfoState]) -> List[MetricInfoState]:
        self.log_step("Step3", "过滤指标信息")

        # LLM 返回空列表时告警
        if not metric_names:
            logger.warning(f"[{self.name}] LLM 判定所有候选指标均与问题无关")

        new_metric_infos: List[MetricInfoState] = []
        # 遍历召回指标信息，保留 LLM 选中的指标
        for metric_info in metric_infos:
            metric_name = metric_info["name"]
            if metric_name in metric_names:
                new_metric_infos.append(metric_info)

        return new_metric_infos


if __name__ == "__main__":
    import asyncio
    import json
    from app.agent.context import DataAgentContext


    async def _test():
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
            "recall_column_keywords": [],
            "recall_columns": [],
            "recall_metric_keywords": [],
            "recall_metric": [],
            "recall_value_keywords": [],
            "recall_values": [],
            "table_infos": [],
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
                },
                {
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
            "date_info": {
                "date": "",
                "weekday": "",
                "quarter": ""
            },
            "db_info": {
                "version": "",
                "dialect": ""
            },
            "sql": "",
        }

        # FilterTable 不依赖外部仓库，仅通过 AIClients 调用 LLM
        runtime = Runtime[DataAgentContext](
            context=DataAgentContext(
                embedding_client=None,
                column_qdrant_repository=None,
                metric_qdrant_repository=None,
                value_es_repository=None,
                meta_mysql_repository=None,
                dw_mysql_repository=None,
            )
        )

        node = FilterMetricNode()
        result = await node(state, runtime)
        print("=== 过滤后的指标信息 ===")
        print(json.dumps(result, indent=4, ensure_ascii=False))


    asyncio.run(_test())
