from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.mysql.column_info_mysql import ColumnInfoMySQL
from app.models.mysql.column_metric_mysql import ColumnMetricMySQL
from app.models.mysql.metric_info_mysql import MetricInfoMySQL
from app.models.mysql.table_info_mysql import TableInfoMySQL


class MetaMysqlRepository:

    def __init__(self, session: AsyncSession):
        self.session = session

    async def save_table_infos(self, table_infos: list[TableInfoMySQL]):
        """向table_info表中保存数据（已存在则更新，不存在则新增）"""
        for info in table_infos:
            await self.session.merge(info)

    async def save_column_infos(self, column_infos: list[ColumnInfoMySQL]):
        """向column_info表中保存数据（已存在则更新，不存在则新增）"""
        for info in column_infos:
            await self.session.merge(info)

    async def save_metric_infos(self, metric_infos: list[MetricInfoMySQL]):
        """向metric_info表中保存数据（已存在则更新，不存在则新增）"""
        for info in metric_infos:
            await self.session.merge(info)

    async def save_column_metric_infos(self, column_metric_infos: list[ColumnMetricMySQL]):
        """向column_metric表中保存数据（已存在则更新，不存在则新增）"""
        for info in column_metric_infos:
            await self.session.merge(info)

    async def get_all_tables(self) -> list[TableInfoMySQL]:
        """获取所有表信息。"""
        result = await self.session.execute(select(TableInfoMySQL))
        return result.scalars().all()

    async def get_columns_by_table(self, table_id: str) -> list[ColumnInfoMySQL]:
        """根据表ID获取该表的所有字段（全量，不限于主外键）。"""
        result = await self.session.execute(
            select(ColumnInfoMySQL).where(ColumnInfoMySQL.table_id == table_id)
        )
        return result.scalars().all()

    async def get_columns_by_table_ids(self, table_ids: list[str]) -> dict[str, list[ColumnInfoMySQL]]:
        """批量根据多个表ID获取字段，一次SQL查询返回全部。

        :param table_ids: 表ID列表
        :return: {table_id: [ColumnInfoMySQL, ...]}
        """
        if not table_ids:
            return {}
        result = await self.session.execute(
            select(ColumnInfoMySQL).where(ColumnInfoMySQL.table_id.in_(table_ids))
        )
        columns = result.scalars().all()
        # 按 table_id 分组
        grouped: dict[str, list[ColumnInfoMySQL]] = {}
        for col in columns:
            grouped.setdefault(col.table_id, []).append(col)
        return grouped

    async def get_column_info_by_id(self, id: str) -> ColumnInfoMySQL:
        """
        根据字段id查询列对象信息
        """
        return await self.session.get(ColumnInfoMySQL, id)

    async def get_column_infos_by_table_id(self, table_id: str) -> list[ColumnInfoMySQL]:
        """
        根据表id，查询表的主外键字段
        """
        query = select(ColumnInfoMySQL).where(
            ColumnInfoMySQL.table_id == table_id,
            ColumnInfoMySQL.role.in_(['primary_key', 'foreign_key'])
        )
        result = await self.session.scalars(query)
        return result.all()

    async def get_table_info_by_id(self, table_id: str) -> TableInfoMySQL:
        """
        根据表id查询表信息TableInfoMysql
        """
        return await self.session.get(TableInfoMySQL, table_id)
