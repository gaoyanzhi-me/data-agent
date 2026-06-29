"""Embedding 客户端管理器。

每次调用新建 HuggingFaceEndpointEmbeddings 实例，避免 aiohttp
event loop 绑定问题（pytest-asyncio 多测试场景）。
"""

from langchain_huggingface import HuggingFaceEndpointEmbeddings

from app.conf.app_config import EmbeddingConfig, app_config


class EmbeddingClientManager:
    """本地 TGI (Text Generation Inference) 端点 embedding 客户端"""

    def __init__(self, config: EmbeddingConfig):
        self.config = config

    def _get_url(self) -> str:
        return f"http://{self.config.host}:{self.config.port}"

    def _new_client(self) -> HuggingFaceEndpointEmbeddings:
        """创建新 client 实例（每次调用新建，无状态 HTTP 无需缓存）。"""
        return HuggingFaceEndpointEmbeddings(model=self._get_url())

    async def batch_vectorization(self, texts: list[str]) -> list[list[float]]:
        """异步批量向量化。"""
        if not texts:
            return []
        client = self._new_client()
        return await client.aembed_documents(texts)

    async def vectorization(self, text: str) -> list[float]:
        """异步单文本向量化。"""
        embeddings = await self.batch_vectorization([text])
        return embeddings[0]


embedding_manager = EmbeddingClientManager(app_config.embedding)
