"""extract_keywords_tool - 从用户自然语言问题中提取关键词。

独立 Tool，不依赖任何召回结果。
输入：原始 query（str）
输出：关键词列表（str，JSON 格式：{"keywords": [...]}）

用于后续 filter_table / filter_metric / generate_sql 阶段，
不喂给三个 recall Sub-Agent（解耦原则）。
"""

from __future__ import annotations

from langchain_core.tools import tool

from app.clients.ai_clients import AIClients
from app.conf.app_config import app_config
from app.core.log import logger

# ============================================================
# 关键词提取提示词（内联，不依赖 app.prompt）
# ============================================================

EXTRACT_KEYWORDS_SYSTEM = """你是一个面向数据分析场景的关键词提取引擎。你的任务是从用户的自然语言数据查询中，精准提取核心关键词，用于后续的字段召回、指标召回和取值召回。

## 核心原则

提取的关键词将服务于三种召回路径：
- **维度关键词** → 匹配数据表的字段/列（如：日期、地区、产品线、用户等级）
- **度量关键词** → 匹配业务指标（如：销售额、转化率、客单价、复购率）
- **取值关键词** → 匹配字段的具体取值（如：北京、会员、已发货、上个月）

## 提取规则

| 序号 | 规则 | 说明 |
|------|------|------|
| 1 | **去停用词** | 移除无信息量的虚词和语气词：的、了、是、在、和、与、吗、呢、吧、啊、什么、怎么、如何、请问、帮我、一下、那个、多少、哪些、一个 |
| 2 | **实体优先** | 优先提取：地名、机构名、品牌名、产品名、时间段、数字范围等命名实体 |
| 3 | **概念保留** | 保留核心分析维度和度量概念，包括专业术语、行业黑话、业务指标名 |
| 4 | **意图词保留** | 保留表达用户操作意图的关键动词：查询、统计、分析、对比、筛选、排序、排名、列出 |
| 5 | **复合词保持整体** | 固定搭配和专有名词（如"大数据平台""华东区域""客户留存率"）保持原样不拆分 |
| 6 | **同义扩展** | 对核心概念补充常用同义表达以提升向量召回覆盖（如同时输出"成交额"和"GMV"、"客单价"和"平均订单金额"）；不确定时只保留原文 |
| 7 | **按重要性排序** | 核心实体和度量词排前，修饰和限定词排后 |
| 8 | **数量控制** | 输出 3-15 个关键词；输入简短则少输出，不强行填充；不引入问题中未出现的概念 |
| 9 | **去重保真** | 同一概念的不同表述只保留一个最优形式（但语义不等价的"同义扩展"关键词应保留各自的变体，不在此规则范围内） |

## 输出要求

- 必须输出严格的 JSON 对象，格式为：{"keywords": ["k1", "k2", ...]}
- 不输出任何解释、思考过程、markdown 标记或附加文本
- 关键词使用中文业务语义；必要时附带常见英文缩写

## 示例

示例输入：
最近一个月北京地区不同产品线的销售额和订单量分别是多少？

示例输出：
{"keywords": ["销售额", "订单量", "北京", "产品线", "最近一个月", "GMV", "成交额", "商品分类", "区域", "下单数量", "商品品类"]}
"""

EXTRACT_KEYWORDS_USER = """用户问题：{user_question}"""


@tool
async def extract_keywords_tool(query: str) -> str:
    """从用户自然语言问题中提取用于 SQL 生成的关键词。

    提取的关键词用于后续的表过滤、指标过滤和 SQL 生成阶段。
    关键词类型包括：实体词、度量词、维度词、时间词、限定词。

    输入：用户的原始自然语言问题。
    输出：JSON 格式的 keyword 列表，例如 {"keywords": ["上月", "GMV", "地区"]}
    """

    # 构建消息（JSONL 微调格式：role: system / role: user）
    messages = [
        {"role": "system", "content": EXTRACT_KEYWORDS_SYSTEM},
        {"role": "user", "content": EXTRACT_KEYWORDS_USER.format(user_question=query)},
    ]

    # 调用 LLM（复用 AIClients 单例，response_format=True 启用 JSON 模式）
    model = AIClients.get_llm_client(model_name=app_config.llm.fast_model_name, response_format=True, max_tokens=1024)

    try:
        response = await model.ainvoke(messages)
    except Exception as e:
        return f"[ERROR] LLM API 调用失败，无法提取关键词: {type(e).__name__}: {e}"

    content = response.content.strip()

    # 验证输出是合法 JSON（包含 keywords 字段）
    if not content.startswith("{"):
        # 尝试从输出中提取 JSON

        # 查找 JSON 部分
        start = content.find("{")
        end = content.rfind("}") + 1
        if start != -1 and end != 0:
            content = content[start:end]

    logger.info(f"提取关键词结果: {content}")
    return content

# 注意：此 Tool 与三个 recall Sub-Agent 完全解耦。
# 主 Agent 的 System Prompt 需明确：
#   "extract_keywords 的结果仅用于 filter/generate/correct 阶段，
#    不喂给 column-recaller / metric-recaller / value-recaller Sub-Agent 避免关键词噪音"
