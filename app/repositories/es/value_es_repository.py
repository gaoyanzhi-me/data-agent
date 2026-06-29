import asyncio

from elasticsearch import AsyncElasticsearch

from app.conf.app_config import app_config
from app.models.es.value_info_es import ValueInfoEs


class ValueESRepository:
    """
    es全文搜索操作的持久层类: 对字段取值进行保存和全文检索
    """

    def __init__(self, client: AsyncElasticsearch):
        self.client = client
        self.es_index_name = app_config.es.index_name

    es_index_mappings = {
        "dynamic": False,
        "properties": {
            "id": {"type": "keyword"},
            "value": {"type": "text", "analyzer": "ik_max_word", "search_analyzer": "ik_smart"},
            "type": {"type": "keyword"},
            "column_id": {"type": "keyword"},
            "column_name": {"type": "keyword"},
            "table_id": {"type": "keyword"},
            "table_name": {"type": "keyword"},
        }
    }

    async def ensure_index(self):
        """
        确保字段值存储集合存在（不存在才创建）
        :return:
        """
        if not await self.client.indices.exists(index=self.es_index_name):
            await self.client.indices.create(
                index=self.es_index_name,
                mappings=self.es_index_mappings
            )

    async def search_value(self, keyword: str, threshold: float = 0.6, limit: int = 5) -> list[ValueInfoEs]:
        """
        根据关键词全文检索字段取值
        :param keyword: 检索关键词
        :param threshold: 最低相关性分数（min_score），低于此值的结果不返回
        :param limit: 返回结果数量上限
        :return: 匹配的 ValueInfoEs 列表
        """
        result = await self.client.search(
            index=self.es_index_name,
            query={
                "match": {
                    "value": {
                        "query": keyword,
                        "analyzer": "ik_smart"
                    }
                }
            },
            min_score=threshold,
            size=limit,
        )
        return [hit["_source"] for hit in result["hits"]["hits"]]

    async def search_values_batch(
        self, keywords: list[str], threshold: float = 0.6, limit: int = 10
    ) -> dict[str, list[ValueInfoEs]]:
        """批量检索多个关键词，并行发出 ES 请求。

        :param keywords: 多个检索关键词
        :param threshold: 最低相关性分数
        :param limit: 每个关键词返回结果数量上限
        :return: {keyword: [ValueInfoEs, ...]}
        """
        async def _search_one(kw: str) -> tuple[str, list[ValueInfoEs]]:
            results = await self.search_value(
                keyword=kw, threshold=threshold, limit=limit
            )
            return kw, results

        tasks = [_search_one(kw) for kw in keywords]
        gathered = await asyncio.gather(*tasks)
        return dict(gathered)

    async def upsert_values(self, value_infos: list[ValueInfoEs], batch_size: int = 20):
        """
        保存数据到ES
        :param value_infos:
        :param batch_size:
        :return:
        """
        for i in range(0, len(value_infos), batch_size):
            batch_value_infos = value_infos[i:i + batch_size]
            operations = []
            for value_info in batch_value_infos:
                operations.append({
                    "index": {
                        "_index": self.es_index_name,
                        "_id": value_info.get("id")
                    }
                })
                operations.append(value_info)
            # 保存批次数据
            await self.client.bulk(
                operations=operations,
            )
