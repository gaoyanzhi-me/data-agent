import yaml
from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState
from app.clients.llm_client import llm_client
from app.core.log import logger
from app.prompt.prompt_loader import load_prompt


async def plan_sql(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    """
    阶段1：生成 SQL 执行计划（结构化 JSON）。
    LLM 只负责逻辑规划，不写 SQL 文本。
    """

    writer = runtime.stream_writer
    writer({"stage": "生成SQL计划"})

    try:
        query = state["query"]
        table_infos = state["table_infos"]
        metric_infos = state["metric_infos"]
        date_info = state["date_info"]
        db_info = state["db_info"]

        # 门禁：无可用表或所有表均无字段 → 提前终止，不调 LLM
        if not table_infos or all(not t.get("columns") for t in table_infos if isinstance(t, dict)):
            return {"error": "未找到与问题相关的数据表，请检查查询内容是否在数据范围内"}

        plan = await llm_client.chat_json(
            system_prompt=load_prompt("plan_sql").format(
                query=query,
                table_infos=yaml.dump(table_infos, allow_unicode=True, sort_keys=False),
                metric_infos=yaml.dump(metric_infos, allow_unicode=True, sort_keys=False),
                date_info=yaml.dump(date_info, allow_unicode=True, sort_keys=False),
                db_info=yaml.dump(db_info, allow_unicode=True, sort_keys=False)
            ),
            user_prompt=query
        )
        logger.info(f"SQL 计划plan：{plan}")

        tables = plan.get("tables", {}) if isinstance(plan, dict) else {}
        if not tables:
            logger.warning("SQL 计划缺少 tables 字段")
            return {"sql": "", "error": "SQL 计划生成失败：缺少表信息"}

        logger.info(f"SQL 计划成功：表={list(tables.values())}, 维度={plan.get('dimensions', [])}")
        return {"plan": plan}

    except Exception as e:
        logger.error(f"SQL 计划生成异常：{str(e)}")
        return {"sql": "", "error": f"SQL 计划生成异常：{str(e)}"}
