from typing import Optional

from elasticsearch import AsyncElasticsearch

from app.conf.app_config import app_config, ESConfig


class EsClientManager:
    def __init__(self, config: ESConfig):
        self.client: Optional[AsyncElasticsearch] = None
        self.config = config

    def _get_url(self):
        return f"http://{self.config.host}:{self.config.port}"

    def init(self):
        self.client = AsyncElasticsearch(
            hosts=[self._get_url()]
        )

    async def close(self):
        await self.client.close()


es_client_manager = EsClientManager(app_config.es)