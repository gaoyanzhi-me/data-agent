import json
from typing import List, Optional

from app.core.log import logger


def clean_llm_content(content) -> List[str]:
    """清洗并解析 LLM 返回结果

    LangChain 的 ChatOpenAI.invoke() 返回的 AIMessage.content 始终是 str，
    即使设置了 response_format={"type": "json_object"}，LLM 返回合法 JSON 字符串，
    但 LangChain 不会自动 json.loads()，需要手动解析。
    """
    try:
        # 1. 如果是字符串，先尝试 JSON 解析
        if isinstance(content, str):
            content = content.strip()
            try:
                content = json.loads(content)
            except json.JSONDecodeError:
                logger.warning(f"LLM返回不是合法JSON，原样使用: {content[:200]}")
                keywords = [content]
                return keywords

        # 2. 解析后的 dict/list 提取 keywords
        if isinstance(content, dict):
            keywords = content.get("keywords", [])
        elif isinstance(content, list):
            keywords = content
        else:
            keywords = [str(content)]
    except Exception as e:
        logger.warning(f"解析LLM结果异常: {e}, 使用原始查询兜底")
        keywords = []

    return keywords


def deduplicate_keywords(
        keywords: List[str],
        add_list: Optional[List[str]] = None
) -> List[str]:
    """
    对关键词列表去重、去空，并可选择追加额外的关键词。
    Args:
        keywords: 原始关键词列表
        add_list: 可选，要追加的关键词列表，为空或None则不追加
    Returns:
        去重、去空后的关键词列表（保持首次出现顺序）
    """
    # 合并列表（如果 add_list 有内容则追加，否则不处理）
    combined = keywords + (add_list if add_list else [])

    # 去重并保持顺序
    deduped = list(dict.fromkeys(combined))

    # 去除空字符串并 strip
    return [str(k).strip() for k in deduped if k and str(k).strip()]
