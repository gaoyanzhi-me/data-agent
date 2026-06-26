from datetime import datetime

from langgraph.runtime import Runtime

from app.agent.base import QueryBaseNode
from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState, DateInfoState, DBInfoState
from app.repositories.mysql.dw_mysql_repository import DwMySQLRepository


class AddExtraContextNode(QueryBaseNode):
    # 节点名称
    name = "add_extra_context_node"

    async def process(self, state: DataAgentState, runtime: Runtime[DataAgentContext]) -> DataAgentState:
        # 获取流对象
        writer = runtime.stream_writer
        # 输出进度信息
        writer({"stage": "添加额外上下文"})
        self.log_step("Step1", "获取信息")
        # 获取repository
        dw_mysql_repository = runtime.context["dw_mysql_repository"]
        # 1.封装当前时间
        self.log_step("Step2", "获取时间信息")
        date_info = self._get_time_context()
        # 2.数据库相关信息
        self.log_step("Step3", "获取数据库信息")
        db_info: DBInfoState = await dw_mysql_repository.get_db_info()
        state["date_info"] = date_info
        state["db_info"] = db_info
        return state

    @staticmethod
    def _get_time_context() -> DateInfoState:
        # 1.1 获取当前时间
        today = datetime.today()
        # 1.2 时间（年月日）
        date = today.strftime("%Y-%m-%d")
        # 1.3 星期
        weekday = today.strftime("%A")
        # 1.4 季度
        month = today.month
        quarter = f"Q{(month - 1) // 3 + 1}"
        # 封装数据
        date_info = DateInfoState(
            date=date,
            weekday=weekday,
            quarter=quarter
        )
        return date_info


if __name__ == "__main__":
    import asyncio
    import json
    from app.agent.context import DataAgentContext
    from app.clients.mysql_client_manager import mysql_client_manager_dw, mysql_client_manager_meta


    async def _test():
        state = {
            "error": "",
            "query": "",
            "keywords": [],
            "recall_column_keywords": [],
            "recall_columns": [],
            "recall_metric_keywords": [],
            "recall_metric": [],
            "recall_value_keywords": [],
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
            "sql": "",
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
                node = AddExtraContextNode()
                result = await node(state, runtime)
                print("=== 添加的上下文信息 ===")
                print(json.dumps(result, indent=4, ensure_ascii=False))


    asyncio.run(_test())
