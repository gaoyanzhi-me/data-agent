import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.mysql_client_manager import mysql_client_manager_dw


class DwMySQLRepository:

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_column_values(self, table_name: str, column_name: str, limit: int = 10):
        """
        查询指定字段的取值
        :param table_name:
        :param column_name:
        :return: ["C001","C002","C003","C004","C005"]
        """
        sql = f"select distinct {column_name} from {table_name} limit {limit}"
        # 执行sql
        result = await self.session.execute(text(sql))
        return result.scalars().all()

    async def get_column_types(self, table_name: str):
        """
        查询表中字段的类型
        :param table_name:
        :return: 字段 {"字段名":"字段类型"}
        """
        # 定义sql
        sql = f"show columns from {table_name}"
        # 执行sql
        result = await self.session.execute(text(sql))

        # 获取结果，组装数据
        return {row.Field: row.Type for row in result.all()}


if __name__ == "__main__":
    async def test1():
        mysql_client_manager_dw.init()
        async with mysql_client_manager_dw.session_factory() as session:
            repository = DwMySQLRepository(session)
            res = await repository.get_column_values("dim_customer", "customer_name")
            print(res)
        await mysql_client_manager_dw.close()


    async def test2():
        mysql_client_manager_dw.init()
        async with mysql_client_manager_dw.session_factory() as session:
            repository = DwMySQLRepository(session)
            res = await repository.get_column_types("dim_customer")
            print(res)
        await mysql_client_manager_dw.close()

    asyncio.run(test1())
    asyncio.run(test2())