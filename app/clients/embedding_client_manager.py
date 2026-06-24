import asyncio
from typing import Optional

from langchain_huggingface import HuggingFaceEndpointEmbeddings

from app.conf.app_config import EmbeddingConfig, app_config


class EmbeddingClientManager:
    """本地 TGI (Text Generation Inference) 端点 embedding 客户端"""

    def __init__(self, config: EmbeddingConfig):
        self.config = config
        self.client: Optional[HuggingFaceEndpointEmbeddings] = None

    def _get_url(self) -> str:
        return f"http://{self.config.host}:{self.config.port}"

    def init(self):
        self.client = HuggingFaceEndpointEmbeddings(model=self._get_url())

    async def batch_vectorization(self, texts: list[str]) -> list[list[float]]:
        """异步批量向量化，透传给底层 HuggingFaceEndpointEmbeddings"""
        if not texts:
            return []
        return await self.client.aembed_documents(texts)

    async def vectorization(self, text: str) -> list[float]:
        """异步单文本向量化"""
        embeddings = await self.batch_vectorization([text])
        return embeddings[0]


embedding_manager = EmbeddingClientManager(app_config.embedding)

if __name__ == "__main__":
    async def test():
        # 初始化客户端对象
        embedding_manager.init()
        # 对文本进行向量嵌入，返回向量
        result = await embedding_manager.batch_vectorization(["hello world"])
        # 输出向量和向量长度
        print(result)
        print(len(result))


    asyncio.run(test())
