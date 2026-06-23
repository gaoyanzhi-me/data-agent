import asyncio
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncEngine, async_sessionmaker, AsyncSession

from app.conf.app_config import app_config, DBConfig


class MysqlClientManager:
    def __init__(self, config: DBConfig):
        self.config = config
        self.engine: Optional[AsyncEngine] = None
        self.session_factory = None

    """
    session_factory配置：
    1.autoflush：自动刷新
        默认值为 True
        控制执行查询前，是否自动将当前会话中未提交的修改到数据库的暂存区（未真正提交事务）
        查询时能查询到修改后的最新数据
        修改的数据只有在提交事务后才真正同步到数据库中

    2.autobegin: 自动开启事务
        默认值为 True
        控制 Session 是否自动为首次数据库操作开启事务，无需开发者手动调用 session.begin()。

    3.expire_on_commit: 
        默认值为 True
        当提交事务后，从数据库查询出来的ORM对象是否会被标记为 “过期”
        如果为True,事务提交后，不能再读取ORM对象中的属性
        如果为False，事务提交后，还可以读取ORM对象中的属性
        
        注意：项目中需要在一个事务中将数据添加到数据库后，后面还需要操作这些数据，那就必须配置为False
    """

    def init(self):
        self.engine = create_async_engine(
            url=self._get_url(),
            pool_size=5,  # 连接池大小
            pool_pre_ping=True  # 是否预先ping数据库
        )
        self.session_factory = async_sessionmaker(
            bind=self.engine,
            autoflush=True,
            autobegin=True,
            expire_on_commit=True
        )

    async def close(self):
        await self.engine.dispose()

    def _get_url(self):
        return (f"mysql+asyncmy://{self.config.user}:{self.config.password}"
                f"@{self.config.host}:{self.config.port}/{self.config.database}?charset=utf8mb4")


mysql_client_manager_dw = MysqlClientManager(app_config.db_dw)
mysql_client_manager_meta = MysqlClientManager(app_config.db_meta)

if __name__ == "__main__":

    async def test():
        # 初始化dw客户端对象
        mysql_client_manager_dw.init()

        # 创建异步会话
        async with mysql_client_manager_dw.session_factory() as session:
            session: AsyncSession  # 声明类型方便后续使用

            # 执行查询sql
            sql = "select * from dim_customer limit 2"
            result = await session.execute(text(sql))

            rows = result.fetchall()  # 所回 [val, val, val]  val是第一列值
            for row in rows:
                print(row)

        # 释放资源
        await mysql_client_manager_dw.close()


    asyncio.run(test())
