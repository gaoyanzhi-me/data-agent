"""Qdrant 客户端管理器。

每次调用新建 AsyncQdrantClient，避免 aiohttp event loop 绑定问题。
"""

from qdrant_client import AsyncQdrantClient

from app.conf.app_config import app_config, QdrantConfig


class QdrantClientManager:
    """Qdrant 客户端管理器（不缓存 client，每次新建）。"""

    def __init__(self, config: QdrantConfig):
        self.config = config

    def _get_url(self) -> str:
        return f"http://{self.config.host}:{self.config.port}"

    def get_client(self) -> AsyncQdrantClient:
        """获取新 AsyncQdrantClient 实例（每次调用新建）。"""
        return AsyncQdrantClient(url=self._get_url())


qdrant_client_manager = QdrantClientManager(app_config.qdrant)
