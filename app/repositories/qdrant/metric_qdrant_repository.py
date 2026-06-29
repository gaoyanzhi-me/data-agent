"""指标信息 Qdrant 向量化持久层。"""

from app.models.qdrant.metric_info_qdrant import MetricInfoQdrant
from app.repositories.qdrant.base import BaseQdrantRepository


class MetricQdrantRepository(BaseQdrantRepository):
    collection_name: str = "data-agent_metric"

    async def upsert_column_embeddings(self, ids: list[str], embeddings: list[list[float]],
                                       payloads: list[MetricInfoQdrant], batch_size: int = 10):
        """保存指标向量到 Qdrant（类型适配后委托基类）。"""
        await self.upsert_embeddings(ids, embeddings, list(payloads), batch_size)

    async def search_embedding(self, embedding: list[float], limit: int = 10):
        """根据向量检索指标。"""
        points = await self.client.query_points(
            collection_name=self.collection_name,
            query=embedding,
            score_threshold=0.6,
            limit=limit,
        )
        return [point.payload for point in points.points]
