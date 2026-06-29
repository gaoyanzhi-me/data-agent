"""search_metrics_tool - Qdrant 向量检索指标信息。

供 metric-recaller Sub-Agent 使用的底层 Tool。
输入：query（str，指标描述或关键词）
输出：匹配的指标列表（str，Markdown 格式）
"""

from __future__ import annotations

from langchain_core.tools import tool

from app.clients.embedding_client_manager import embedding_manager
from app.clients.qdrant_client_manager import qdrant_client_manager
from app.repositories.qdrant.metric_qdrant_repository import MetricQdrantRepository


@tool
async def search_metrics_tool(query: str, limit: int = 10) -> str:
    """在 Qdrant 向量数据库中语义搜索业务指标。

    输入自然语言描述（如"成交额"、"转化率"），返回匹配的指标定义。
    每个结果包含：指标名、描述、相关字段、别名。

    用于 metric-recaller Sub-Agent 检索与用户问题相关的业务指标。

    参数：
        query: 指标描述或关键词
        limit: 返回结果数量上限（默认 10）
    """
    try:
        # 1. 向量化查询文本
        embedding = await embedding_manager.vectorization(query)

        # 2. 获取 Qdrant client（每次新建，避免 event loop 绑定问题）
        from app.clients.qdrant_client_manager import qdrant_client_manager
        qdrant_client = qdrant_client_manager.get_client()

        # 3. 调用 Qdrant 检索
        repo = MetricQdrantRepository(qdrant_client)
        results = await repo.search_embedding(
            embedding=embedding,
            limit=limit,
        )
    except ConnectionError as e:
        return f"[ERROR] Qdrant 连接失败，无法检索指标: {e}"
    except Exception as e:
        return f"[ERROR] 指标检索异常: {type(e).__name__}: {e}"
    finally:
        # 4. 关闭 Qdrant client（释放 aiohttp 连接）
        try:
            await qdrant_client.close()
        except Exception:
            pass

    # 4. 格式化为 LLM 友好的 Markdown
    if not results:
        return "未找到匹配指标"

    lines = ["## 召回指标结果\n"]
    for i, r in enumerate(results, 1):
        score = r.get("score", "?")
        lines.append(
            f"### {i}. {r.get('name', '未知')} (评分: {score})\n"
            f"- 描述: {r.get('description', '')}\n"
            f"- 相关字段: {', '.join(r.get('relevant_columns', []))}\n"
            f"- 别名: {', '.join(r.get('alias', []))}\n"
        )

    return "\n".join(lines)


__all__ = ["search_metrics_tool"]
