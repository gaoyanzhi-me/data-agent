"""search_values_tool - Elasticsearch 批量全文检索字段取值。

主 Agent 的直接工具。接受关键词列表，并行发 ES 请求，一次调用全部返回。
"""
from __future__ import annotations

from langchain_core.tools import tool

from app.clients.es_client_manager import es_client_manager
from app.repositories.es.value_es_repository import ValueESRepository


@tool
async def search_values_tool(keywords: list[str], limit: int = 10) -> str:
    """在 Elasticsearch 中批量全文搜索字段取值。

    接受一个关键词列表（如 ["华东", "手机", "2024年"]），
    并行检索所有关键词，一次调用全部返回。
    每个结果包含：取值、所属字段、所属表。

    参数：
        keywords: 字段取值关键词列表（如地名、产品名、客户名），
                  必须把用户问题中所有实体一次性传入
        limit: 每个关键词返回结果数量上限（默认 10）
    """
    try:
        if es_client_manager.client is None:
            es_client_manager.init()

        repo = ValueESRepository(es_client_manager.client)
        all_results = await repo.search_values_batch(
            keywords=keywords,
            threshold=0.5,
            limit=limit,
        )
    except ConnectionError as e:
        return f"[ERROR] Elasticsearch 连接失败: {e}"
    except Exception as e:
        return f"[ERROR] 取值检索异常: {type(e).__name__}: {e}"

    # 格式化为 LLM 友好的 Markdown，按关键词分组
    if not all_results or all(not v for v in all_results.values()):
        kw_list = "、".join(keywords)
        return f"未找到与 '{kw_list}' 相关的字段取值"

    lines: list[str] = []
    total_count = 0
    for keyword, results in all_results.items():
        if not results:
            lines.append(f"### '{keyword}': 无匹配结果\n")
            continue

        lines.append(f"### '{keyword}' 匹配 {len(results)} 条:\n")
        for i, r in enumerate(results, 1):
            score = r.get("score", "?")
            lines.append(
                f"{i}. **{r.get('value', '未知')}** (评分: {score})\n"
                f"   - 字段: `{r.get('column_name', '未知')}`\n"
                f"   - 表: `{r.get('table_name', '未知')}`\n"
            )
            total_count += 1

    header = f"## 取值召回结果（共 {total_count} 条）\n"
    return header + "\n".join(lines)


__all__ = ["search_values_tool"]
