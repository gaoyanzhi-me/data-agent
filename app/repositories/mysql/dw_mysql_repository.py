import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.mysql_client_manager import mysql_client_manager_dw


class DwMySQLRepository:

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_column_values(self, table_name: str, column_name: str, limit: int = 10000):
        """
        查询指定字段的取值，使用表的第一列作为行ID
        :param table_name: 表名
        :param column_name: 字段名
        :param limit: 限制数量
        :return: [{"row_id": "1", "value": "C001"}, {"row_id": "2", "value": "C002"}, ...]
        """
        # 1. 获取表的第一列名
        first_column = await self.get_table_first_column(table_name)

        # 2. 构建查询（使用第一列作为row_id）
        sql = f"""
            SELECT 
                {first_column} as row_id, 
                {column_name} as value 
            FROM {table_name} 
            WHERE {column_name} IS NOT NULL 
            ORDER BY {first_column}
            LIMIT {limit}
        """

        result = await self.session.execute(text(sql))
        rows = result.fetchall()

        return [
            {
                "row_id": str(row.row_id),
                "value": str(row.value) if row.value is not None else ""
            }
            for row in rows
        ]

    async def get_table_first_column(self, table_name: str) -> str:
        """
        获取表的第一列名（通常是主键id）
        :param table_name: 表名
        :return: 列名
        """
        sql = f"""
            SELECT COLUMN_NAME
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_NAME = :table_name
            ORDER BY ORDINAL_POSITION
            LIMIT 1
        """

        result = await self.session.execute(text(sql), {"table_name": table_name})
        row = result.fetchone()

        if row:
            return row[0]
        else:
            raise ValueError(f"表 {table_name} 不存在或没有列")

    async def get_column_types(self, table_name: str):
        """
        查询表中字段的类型
        :param table_name:
        :return: 字段 {"字段名":"字段类型"}
        """
        # 定义sql
        sql = text("""
                   SELECT COLUMN_NAME, DATA_TYPE
                   FROM INFORMATION_SCHEMA.COLUMNS
                   WHERE TABLE_SCHEMA = DATABASE()
                     AND TABLE_NAME = :table_name
                   """)
        result = await self.session.execute(sql, {"table_name": table_name})
        return {row.COLUMN_NAME: row.DATA_TYPE for row in result.all()}


if __name__ == "__main__":
    # async def test1():
    #     mysql_client_manager_dw.init()
    #     async with mysql_client_manager_dw.session_factory() as session:
    #         repository = DwMySQLRepository(session)
    #         res = await repository.get_column_values("dim_customer", "customer_name")
    #         print(res)
    #     await mysql_client_manager_dw.close()
    #
    #
    # async def test2():
    #     mysql_client_manager_dw.init()
    #     async with mysql_client_manager_dw.session_factory() as session:
    #         repository = DwMySQLRepository(session)
    #         res = await repository.get_table_first_column("dim_customer")
    #         print(res)
    #     await mysql_client_manager_dw.close()

    async def test3():
        mysql_client_manager_dw.init()
        async with mysql_client_manager_dw.session_factory() as session:
            repository = DwMySQLRepository(session)
            res = await repository.get_column_types("dim_customer")
            print(res)
        await mysql_client_manager_dw.close()

    # asyncio.run(test1())
    # asyncio.run(test2())
    asyncio.run(test3())
