from langgraph.runtime import Runtime

from app.agent.base import QueryBaseNode
from app.agent.context import DataAgentContext
from app.agent.exceptions import StateFieldError
from app.agent.state import DataAgentState
from app.core.log import logger
from app.repositories.mysql.dw_mysql_repository import DwMySQLRepository


# 执行sql
class ExecuteSqlNode(QueryBaseNode):
    # 节点名称
    name = "execute_sql_node"

    async def process(self, state: DataAgentState, runtime: Runtime[DataAgentContext]) -> DataAgentState:
        # 获取流对象
        writer = runtime.stream_writer
        # 输出进度信息
        writer({"stage": "执行sql"})
        try:
            # 获取sql语句
            sql = state["sql"]
            # repository
            dw_mysql_repository = runtime.context["dw_mysql_repository"]

            # 执行 [{"销售总额"：41099.5}]
            result = await dw_mysql_repository.execute_sql(sql)
            # 输出结果
            writer({"result": result})
            logger.info(f"执行sql成功：{result}")
            return state
        except Exception as e:
            logger.error(f"执行sql异常：{str()}")
            raise StateFieldError(
                node_name=self.name,
                field_name="sql",
                message=f"执行sql异常：{str(e)}"
            )


if __name__ == "__main__":
    import asyncio
    from app.agent.context import DataAgentContext
    from app.clients.mysql_client_manager import mysql_client_manager_dw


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
                node = ExecuteSqlNode()
                await node(state, runtime)

    asyncio.run(_test())
