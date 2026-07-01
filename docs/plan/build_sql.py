from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState
from app.core.log import logger


def _col(expr_with_alias: str) -> str:
    """从 'table.col AS 别名' 中提取纯列引用 'table.col'。"""
    return expr_with_alias.split(" AS ")[0].strip()


def _alias(expr_with_alias: str) -> str:
    """从 'table.col AS 别名' 中提取别名部分。"""
    parts = expr_with_alias.split(" AS ")
    return parts[-1].strip()


def _fix_dimension(dim: str) -> str:
    """
    如果 dimension 用了 _id 列，自动替换为对应的 _name 列。
    "p.product_id AS 商品"     → "p.product_name AS 商品"
    "p.product_id AS product_id" → "p.product_name AS 商品"
    "p.product_id"              → "p.product_name AS product_name"
    """
    parts = dim.split(" AS ")
    col_ref = parts[0].strip()
    alias = parts[1].strip() if len(parts) > 1 else col_ref.rsplit(".", 1)[-1]
    if col_ref.endswith("_id"):
        name_ref = col_ref.replace("_id", "_name")
        # 别名也修：product_id → product_name，没有 AS 时也要修
        if alias.endswith("_id"):
            alias = alias.replace("_id", "_name")
        return f"{name_ref} AS {alias}"
    return dim


def _build_from(tables: dict[str, str], joins: list[dict]) -> str:
    """拼装 FROM + JOIN + ON 子句。"""
    entries = list(tables.items())
    alias, name = entries[0]
    result = f"{name} {alias}"
    for i, j in enumerate(joins):
        next_alias, next_name = entries[i + 1]
        result += f"\nJOIN {next_name} {next_alias} ON {j['left']} = {j['right']}"
    return result


async def build_sql(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    """
    阶段2：根据 JSON 计划，用代码拼装 SQL（不调 LLM）。
    """

    writer = runtime.stream_writer
    writer({"stage": "拼装SQL"})

    try:
        plan = state.get("plan")
        if not plan:
            return {"error": "缺少 SQL 计划,生成SQL失败"}

        tables: dict = plan.get("tables", {})
        joins: list = plan.get("joins", [])
        dimensions: list = plan.get("dimensions", [])
        measures: list = plan.get("measures", [])
        filters: list = plan.get("filters", [])
        window: dict | None = plan.get("window")

        # 自动修正：_id 列替换为 _name 列
        dimensions = [_fix_dimension(d) for d in dimensions]

        # SELECT 列表
        select_cols = [*dimensions]
        for m in measures:
            select_cols.append(f"{m['expr']} AS {m['alias']}")

        if not window:
            sql = f"SELECT\n    {',\n     '.join(select_cols)}\nFROM {_build_from(tables, joins)}"
            if filters:
                sql += f"\nWHERE {' AND '.join(filters)}"
            group_cols = [_col(d) for d in dimensions]
            if group_cols:
                sql += f"\nGROUP BY {', '.join(group_cols)}"
        else:
            inner = ",\n    ".join(select_cols)
            partition = ", ".join(window["partition"])
            partition_clause = f"PARTITION BY {partition} " if partition else ""
            order_by = ", ".join(
                f"{o['expr']} {o.get('dir', 'ASC')}" for o in window["order"]
            )
            win_alias = window.get("alias", "rn")

            sql = (
                f"WITH ranked AS (\n"
                f"    SELECT\n"
                f"        {inner},\n"
                f"        {window['fn']}() OVER ({partition_clause}ORDER BY {order_by}) AS {win_alias}\n"
                f"    FROM {_build_from(tables, joins)}\n"
            )
            if filters:
                sql += f"    WHERE {' AND '.join(filters)}\n"
            # GROUP BY: dimensions + window partition + 维度表主键
            group_cols = [_col(d) for d in dimensions]
            for p in window.get("partition", []):
                if p not in group_cols:
                    group_cols.append(p)
            for alias, table_name in tables.items():
                if table_name.startswith("dim_"):
                    pk = f"{alias}.{table_name.replace('dim_', '')}_id"
                    if pk not in group_cols:
                        group_cols.append(pk)
            if group_cols:
                sql += f"    GROUP BY {', '.join(group_cols)}\n"
            sql += ")\n"
            # 外层 SELECT
            outer_cols = [_alias(d) for d in dimensions] + [m["alias"] for m in measures]
            sql += f"SELECT {', '.join(outer_cols)}\nFROM ranked\n"
            sql += f"WHERE {win_alias} <= 3\n"
            sql += f"ORDER BY {', '.join([_alias(d) for d in dimensions])}, {win_alias}"

        logger.info(f"拼装SQL成功：{sql[:100]}...")
        return {"sql": sql}

    except Exception as e:
        logger.error(f"SQL 拼装异常：{str(e)}")
        return {"error": f"SQL 拼装异常：{str(e)}"}
