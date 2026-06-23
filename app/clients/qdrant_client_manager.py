from typing import Optional

from qdrant_client import AsyncQdrantClient

from app.conf.app_config import app_config, QdrantConfig


class QdrantClientManager():
    def __init__(self, config: QdrantConfig):
        self.client: Optional[AsyncQdrantClient] = None
        self.config = config

    def _get_url(self):
        return f"http://{self.config.host}:{self.config.port}"

    def init(self):
        self.client = AsyncQdrantClient(url=self._get_url())

    async def close(self):
        await self.client.close()


qdrant_client_manager = QdrantClientManager(app_config.qdrant)