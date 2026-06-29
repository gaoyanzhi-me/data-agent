"""Qdrant 仓库基类——提供通用的 collection 管理和 upsert 逻辑。"""

from qdrant_client import AsyncQdrantClient, models

from app.conf.app_config import app_config


class BaseQdrantRepository:
    """Qdrant 向量仓库基类，封装 collection 创建和批量 upsert 的通用逻辑。

    子类只需定义 `collection_name` 即可复用 ensure_collection() 和 upsert_embeddings()。
    """

    collection_name: str

    def __init__(self, client: AsyncQdrantClient):
        self.client = client

    async def ensure_collection(self):
        """确保向量集合存在（不存在才创建）。"""
        if not await self.client.collection_exists(collection_name=self.collection_name):
            await self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=models.VectorParams(
                    size=app_config.qdrant.embedding_size,
                    distance=models.Distance.COSINE,
                ),
            )

    async def upsert_embeddings(self, ids: list[str], embeddings: list[list[float]],
                                payloads: list[dict], batch_size: int = 10):
        """批量 upsert 向量到 Qdrant。

        :param ids: 点 ID 列表（UUID字符串）
        :param embeddings: 向量列表
        :param payloads: payload 列表
        :param batch_size: 每批写入数量
        """
        zipped = list(zip(ids, embeddings, payloads))
        for i in range(0, len(zipped), batch_size):
            batch = zipped[i:i + batch_size]
            points = [
                models.PointStruct(id=pid, payload=pl, vector=vec)
                for pid, vec, pl in batch
            ]
            await self.client.upsert(
                collection_name=self.collection_name,
                points=points,
            )
