from langgraph.runtime import Runtime

from app.agent.base import QueryBaseNode
from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState
from app.core.log import logger
from app.repositories.mysql.dw_mysql_repository import DwMySQLRepository


# 校验sql节点
class ValidateSqlNode(QueryBaseNode):
    # 节点名称
    name = "validate_sql_node"

    async def process(self, state: DataAgentState, runtime: Runtime[DataAgentContext]) -> DataAgentState:
        # 获取流对象
        writer = runtime.stream_writer
        # 输出进度信息
        writer({"stage": "校验sql是否正确"})
        # 获取sql语句
        sql = state["sql"]
        try:
            # 获取repository
            dw_mysql_repository = runtime.context["dw_mysql_repository"]
            # 验证sql
            await dw_mysql_repository.validate_sql(sql)

            logger.info(f"sql验证正确：{sql}")
            state["error"] = ""
            return state
        except Exception as e:
            logger.info(f"sql验证失败：{sql}")
            state["error"] = f"校验sql异常：str{str(e)}"
            return state


if __name__ == "__main__":
    import asyncio
    import json
    from app.agent.context import DataAgentContext
    from app.clients.mysql_client_manager import mysql_client_manager_dw, mysql_client_manager_meta


    async def _test():
        state = {
            "error": "",
            "sql": "SELECT r.region_name AS 地区, SUM(o.order_amount) AS 销售额 FROM fact_order o JOIN dim_region r ON o.region_id = r.region_id WHERE o.date_id BETWEEN 20250101 AND 20251231 GROUP BY r.region_name ORDER BY 销售额 DESC LIMIT 3"
        }
        async with mysql_client_manager_dw:
            # 使用 async with 管理 session
            async with mysql_client_manager_dw.session_factory() as dw_session:
                dw_mysql_repository = DwMySQLRepository(dw_session)
                runtime = Runtime[DataAgentContext](
                    context=DataAgentContext(
                        dw_mysql_repository=dw_mysql_repository,
                    )
                )
                node = ValidateSqlNode()
                result = await node(state, runtime)
                print("=== 校验sql结果 ===")
                print(json.dumps(result, indent=4, ensure_ascii=False))


    asyncio.run(_test())
