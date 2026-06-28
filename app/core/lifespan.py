# 负责定义FastAPI生命周期事件
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.clients.embedding_client_manager import embedding_manager
from app.clients.es_client_manager import es_client_manager
from app.clients.mysql_client_manager import mysql_client_manager_meta, mysql_client_manager_dw
from app.clients.qdrant_client_manager import qdrant_client_manager


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 应用启动时，初始化客户端
    embedding_manager.init()
    qdrant_client_manager.init()
    es_client_manager.init()
    mysql_client_manager_meta.init()
    mysql_client_manager_dw.init()

    yield

    # 应用关闭前，释放资源
    await qdrant_client_manager.close()
    await es_client_manager.close()
    await mysql_client_manager_meta.close()
    await mysql_client_manager_dw.close()
