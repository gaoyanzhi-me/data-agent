from typing import Optional

import aiohttp

from app.conf.app_config import app_config, EmbeddingConfig


class EmbeddingClientManager:
    """本地 TGI (Text Generation Inference) 端点 embedding 客户端"""

    def __init__(self, config: EmbeddingConfig):
        self.client: Optional[aiohttp.ClientSession] = None
        self.config = config

    def _get_url(self):
        return f"http://{self.config.host}:{self.config.port}"

    def init(self):
        self.client = aiohttp.ClientSession()

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        """调用 TGI /embed 接口，返回向量列表"""
        url = f"{self._get_url()}/embed"
        async with self.client.post(url, json={"inputs": texts}) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def close(self):
        if self.client:
            await self.client.close()
            self.client = None


embedding_manager = EmbeddingClientManager(app_config.embedding)
