"""search_columns_tool - Qdrant 批量向量检索字段信息。

接受查询文本列表，批量向量化后并行检索 Qdrant，一次返回全部结果。
"""
from __future__ import annotations

import asyncio

from langchain_core.tools import tool

from app.clients.embedding_client_manager import embedding_manager
from app.clients.qdrant_client_manager import qdrant_client_manager
from app.repositories.qdrant.column_qdrant_repository import ColumnQdrantRepository


@tool
async def search_columns_tool(queries: list[str], limit: int = 10) -> str:
    """在 Qdrant 向量数据库中批量语义搜索数据库字段。

    接受多个查询文本（如 ["客户名称", "订单金额", "地区"]），
    批量向量化后并行检索，一次调用全部返回。
    每个结果包含：字段名、类型、所属表、描述。

    参数：
        queries: 字段描述或关键词列表，必须把所有相关概念一次性传入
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
        repo = ColumnQdrantRepository(qdrant_client)

        # 3. 并行检索所有 embedding
        async def _search_one(emb: list[float], query_text: str):
            results = await repo.search(
                embedding=emb,
                score_threshold=0.5,
                limit=limit,
            )
            return query_text, results

        search_tasks = [
            _search_one(emb, q) for emb, q in zip(embeddings, queries, strict=False)
        ]
        gathered = await asyncio.gather(*search_tasks)
    except ConnectionError as e:
        return f"[ERROR] Qdrant 连接失败，无法检索字段: {e}"
    except Exception as e:
        return f"[ERROR] 字段检索异常: {type(e).__name__}: {e}"
    finally:
        try:
            await qdrant_client.close()
        except Exception:
            pass

    # 4. 合并结果，按查询分组，去重（同字段只保留最高分）
    seen: dict[str, float] = {}  # id/name -> best score
    grouped: dict[str, list[tuple[dict, float]]] = {}  # query -> [(result, score)]

    for query_text, results in gathered:
        grouped[query_text] = []
        for r in results:
            r_id = r.get("id", r.get("name", ""))
            score = r.get("score", 0)
            if r_id not in seen or score > seen[r_id]:
                seen[r_id] = score
                grouped[query_text].append((r, score))

    # 5. 格式化为 Markdown
    total_count = sum(len(v) for v in grouped.values())
    if total_count == 0:
        return "未找到匹配字段"

    lines: list[str] = [f"## 召回字段结果（共 {total_count} 条）\n"]
    for query_text, items in grouped.items():
        if not items:
            lines.append(f"### '{query_text}': 无匹配结果\n")
            continue
        lines.append(f"### '{query_text}' 匹配 {len(items)} 条:\n")
        for r, score in items:
            lines.append(
                f"- **{r.get('name', '未知')}** (评分: {score:.3f}) "
                f"— 类型: {r.get('type', '?')}，"
                f"表: {r.get('table_id', '?')}，"
                f"描述: {r.get('description', '')}\n"
            )

    return "\n".join(lines)


__all__ = ["search_columns_tool"]
