from app.models.qdrant.column_info_qdrant import ColumnInfoQdrant
from app.repositories.qdrant.base import BaseQdrantRepository


class ColumnQdrantRepository(BaseQdrantRepository):
    collection_name: str = "data-agent_column"

    async def upsert_column_embeddings(self, ids: list[str], embeddings: list[list[float]],
                                       payloads: list[ColumnInfoQdrant], batch_size: int = 10):
        """保存字段向量到 Qdrant（类型适配后委托基类）。"""
        await self.upsert_embeddings(ids, embeddings, list(payloads), batch_size)

    async def search(self, embedding: list[float], score_threshold: float = 0.6, limit: int = 5) -> list[
        ColumnInfoQdrant]:
        results = await self.client.query_points(
            collection_name=self.collection_name,
            query=embedding,
            score_threshold=score_threshold,
            limit=limit,
        )
        return [point.payload for point in results.points]
