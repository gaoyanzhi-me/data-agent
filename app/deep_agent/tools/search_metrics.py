"""search_metrics_tool - Qdrant 批量向量检索指标信息。

接受查询文本列表，批量向量化后并行检索 Qdrant，一次返回全部结果。
"""
from __future__ import annotations

import asyncio

from langchain_core.tools import tool

from app.clients.embedding_client_manager import embedding_manager
from app.clients.qdrant_client_manager import qdrant_client_manager
from app.repositories.qdrant.metric_qdrant_repository import MetricQdrantRepository


@tool
async def search_metrics_tool(queries: list[str], limit: int = 10) -> str:
    """在 Qdrant 向量数据库中批量语义搜索业务指标。

    接受多个查询文本（如 ["成交额", "转化率", "客单价"]），
    批量向量化后并行检索，一次调用全部返回。
    每个结果包含：指标名、描述、相关字段、别名。

    参数：
        queries: 指标描述或关键词列表，必须把所有相关概念一次性传入
        limit: 每个查询返回结果数量上限（默认 10）
    """
    if not queries:
        return "未提供查询文本"

    try:
        # 1. 批量向量化（一次 API 调用）
        embeddings = await embedding_manager.batch_vectorization(queries)
    except ConnectionError as e:
        return f"[ERROR] Embedding 服务连接失败: {e}"
    except Exception as e:
        return f"[ERROR] 向量化失败: {type(e).__name__}: {e}"

    # 2. 获取 Qdrant client（重用同一个连接）
    qdrant_client = qdrant_client_manager.get_client()
    try:
        repo = MetricQdrantRepository(qdrant_client)

        # 3. 并行检索所有 embedding
        async def _search_one(emb: list[float], query_text: str):
            results = await repo.search_embedding(
                embedding=emb,
                limit=limit,
            )
            return query_text, results

        search_tasks = [
            _search_one(emb, q) for emb, q in zip(embeddings, queries, strict=False)
        ]
        gathered = await asyncio.gather(*search_tasks)
    except ConnectionError as e:
        return f"[ERROR] Qdrant 连接失败，无法检索指标: {e}"
    except Exception as e:
        return f"[ERROR] 指标检索异常: {type(e).__name__}: {e}"
    finally:
        try:
            await qdrant_client.close()
        except Exception:
            pass

    # 4. 合并结果，按查询分组
    total_count = sum(len(v) for _, v in gathered)
    if total_count == 0:
        return "未找到匹配指标"

    lines: list[str] = [f"## 召回指标结果（共 {total_count} 条）\n"]
    for query_text, results in gathered:
        if not results:
            lines.append(f"### '{query_text}': 无匹配结果\n")
            continue
        lines.append(f"### '{query_text}' 匹配 {len(results)} 条:\n")
        for r in results:
            score = r.get("score", "?")
            lines.append(
                f"- **{r.get('name', '未知')}** (评分: {score}) "
                f"— {r.get('description', '')}，"
                f"字段: {', '.join(r.get('relevant_columns', []))}，"
                f"别名: {', '.join(r.get('alias', []))}\n"
            )

    return "\n".join(lines)


__all__ = ["search_metrics_tool"]
