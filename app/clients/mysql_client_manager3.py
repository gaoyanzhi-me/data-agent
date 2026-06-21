"""
操作mysql数据库数据的客户端管理器模块
"""
import asyncio
from typing import Optional, Generic

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine, AsyncSession, async_sessionmaker

from app.conf.app_config import app_config
from app.conf.app_config import DBConfig

class MysqlClientManager:
    def __init__(self, config: DBConfig):
        self.config = config
        self.engin: Optional[AsyncEngine] = None
        self.session_factory: Optional[async_sessionmaker] = None

    # 获取连接字符串
    def _get_url(self):
        return f"mysql+asyncmy://{self.config.user}:{self.config.password}@{self.config.host}:{self.config.port}/{self.config.database}?charset=utf8mb4"
    # 初始化
    def init(self):
        # 创建一个异步引擎
        self.engin = create_async_engine(
            self._get_url(),
            pool_size=10, # 内部连接池中缓存的长久连接数   默认是5
            pool_pre_ping = True, # 是否开启自动检测连接是否可用的开关，true代表开启检测，防止连接意外被关闭导致失败 默认是False
        )
        # 创建一个异步会话工厂
        self.session_factory = async_sessionmaker(
            self.engin,
            autoflush=False,  # 查询看不到前面未提交的修改
            autobegin=True,  # 自动开启事务
            expire_on_commit=False  # 提交事务后，ORM对象不过期，还可以读取它的属性数据
        )

    # 释放资源
    async def close(self):
        await self.engin.dispose()

# 创建操作dw库的客户端管理器
dwMysqlClientManager = MysqlClientManager(app_config.db_dw)
# 创建操作meta库的客户端管理器
metaMysqlClientManager = MysqlClientManager(app_config.db_meta)

if __name__  == "__main__":

    async def test():
        # 初始化dw客户端对象
        dwMysqlClientManager.init()

        # if dwMysqlClientManager.session_factory is None:
        #     raise RuntimeError("session_factory not initialized")

        # 创建异步会话
        async with dwMysqlClientManager.session_factory() as session:
            session: AsyncSession # 声明类型方便后续使用

            # 执行查询sql
            sql = "select * from dim_customer limit 2"
            result = await session.execute(text(sql))

            # 读取数据
            """
            result.all()    返回 [row, row, row]  row是可迭代的对象
            result.mappings().all() 返回 [rowMapping, rowMapping, rowMapping]  rowMapping是包含一行数据的字段名和字段值的对象
            result.scalars().all() 所回 [val, val, val]  val是第一列值
            """

            # rows = result.all()  # 返回 [row, row, row]   row是可迭代的对象
            # for row in rows:
            #     for val in row:
            #         print(val)

            # rows = result.mappings().all() # 返回 [rowMapping, rowMapping, rowMapping]  rowMapping是包含一行数据的字段名和字段值的对象
            # for row in rows:
            #     for key, val in row.items():
            #         print(key, val)

            rows = result.scalars().all()  # 所回 [val, val, val]  val是第一列值
            for row in rows:
                print(row)

        # 释放资源
        await dwMysqlClientManager.close()

    asyncio.run(test())