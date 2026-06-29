"""search_values_tool - Elasticsearch 全文检索字段取值。

供 value-recaller Sub-Agent 使用的底层 Tool。
输入：keyword（str，字段取值关键词）
输出：匹配的字段取值列表（str，Markdown 格式）
"""

from __future__ import annotations

from langchain_core.tools import tool

from app.clients.es_client_manager import es_client_manager
from app.repositories.es.value_es_repository import ValueESRepository


@tool
async def search_values_tool(keyword: str, limit: int = 10) -> str:
    """在 Elasticsearch 中全文搜索字段取值。

    输入具体实体名（如"华东"、"手机"），返回包含该关键词的字段取值。
    每个结果包含：取值、所属字段、所属表。

    用于 value-recaller Sub-Agent 检索用户问题中提到的具体实体取值。

    参数：
        keyword: 字段取值关键词（如地名、产品名、客户名）
        limit: 返回结果数量上限（默认 10）
    """
    try:
        # 确保 ES 连接已初始化
        if es_client_manager.client is None:
            es_client_manager.init()

        # 调用 ES 全文检索
        repo = ValueESRepository(es_client_manager.client)
        results = await repo.search_value(
            keyword=keyword,
            threshold=0.5,  # 降低阈值，让 Sub-Agent 自行过滤
            limit=limit,
        )
    except ConnectionError as e:
        return f"[ERROR] Elasticsearch 连接失败，无法检索取值 '{keyword}': {e}"
    except Exception as e:
        return f"[ERROR] 取值检索异常: {type(e).__name__}: {e}"

    # 格式化为 LLM 友好的 Markdown
    if not results:
        return f"未找到包含 '{keyword}' 的字段取值"

    lines = [f"## 召回取值结果（关键词: {keyword}）\n"]
    for i, r in enumerate(results, 1):
        score = r.get("score", "?")
        lines.append(
            f"### {i}. {r.get('value', '未知')} (评分: {score})\n"
            f"- 字段: {r.get('column_name', '未知')}\n"
            f"- 表: {r.get('table_name', '未知')}\n"
        )

    return "\n".join(lines)


__all__ = ["search_values_tool"]
