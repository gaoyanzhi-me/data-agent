"""get_table_schema_tool - 批量获取数据库表结构信息。

输入：table_names（list[str]，可选）
输出：表结构信息（str，Markdown 格式）

不指定 table_names 时返回所有可用表列表。
指定多个 table_name 时一次返回所有表的完整字段定义。
"""

from __future__ import annotations

from langchain_core.tools import tool

from app.clients.mysql_client_manager import mysql_client_manager_meta
from app.repositories.mysql.meta_mysql_repository import MetaMysqlRepository


# 单次查询内的表结构缓存：key 为排序后的表名元组，value 为格式化后的 Markdown 结果
_table_schema_cache: dict[tuple[str, ...], str] = {}


def clear_table_schema_cache() -> None:
    """清空表结构缓存。应在每次新查询开始时调用。"""
    _table_schema_cache.clear()


@tool
async def get_table_schema_tool(table_names: list[str] = None) -> str:
    """批量获取数据表结构信息。

    用于查看数据库中可用的表和字段定义。
    
    不指定 table_names 时返回所有可用表及其描述。
    指定多个表名时，一次返回所有表的完整字段定义（字段名、类型、主键/外键、描述）。
    必须把需要用到的表名**一次性全部传入**，禁止逐表调用。

    参数：
        table_names: 表名列表（可选）。不提供时列出所有表。
    """
    if table_names is None:
        table_names = []

    # 构造缓存 key：空列表表示"全部表"，用特殊标记；非空时用排序后的表名元组
    cache_key: tuple[str, ...] = ("__all__",) if not table_names else tuple(sorted(table_names))
    if cache_key in _table_schema_cache:
        return _table_schema_cache[cache_key]

    # 确保 MySQL 连接已初始化
    if mysql_client_manager_meta.session_factory is None:
        mysql_client_manager_meta.init()

    # 第一次 session：获取所有表列表
    async with mysql_client_manager_meta.session_factory() as session:
        repo = MetaMysqlRepository(session)
        try:
            tables = await repo.get_all_tables()
        except ConnectionError as e:
            return f"[ERROR] MySQL meta 库连接失败，无法获取表结构: {e}"
        except Exception as e:
            return f"[ERROR] 获取表列表异常: {type(e).__name__}: {e}"

    if not table_names:
        # 返回所有表列表
        lines = ["## 可用数据表\n"]
        for t in tables:
            lines.append(f"### {t.name} ({t.role})\n{t.description}\n")
        result = "\n".join(lines)
        _table_schema_cache[cache_key] = result
        return result

    # 查找指定的表
    table_map: dict[str, object] = {}  # table_name -> TableInfoMySQL
    for t in tables:
        if t.name in table_names:
            table_map[t.name] = t

    not_found = set(table_names) - set(table_map.keys())
    if not_found:
        available = ", ".join([t.name for t in tables])
        return f"未找到表：{', '.join(not_found)}。可用表：{available}"

    # 第二次 session：批量获取所有指定表的字段
    table_ids = [t.id for t in table_map.values()]
    async with mysql_client_manager_meta.session_factory() as session:
        repo = MetaMysqlRepository(session)
        try:
            columns_by_table_id = await repo.get_columns_by_table_ids(table_ids)
        except Exception as e:
            return f"[ERROR] 获取表字段信息异常: {type(e).__name__}: {e}"

    # 格式化为 Markdown（每个表一个 section）
    lines: list[str] = ["## 表结构信息\n"]

    for name in table_names:
        t = table_map[name]
        columns = columns_by_table_id.get(t.id, [])

        lines.append(f"### 表: {t.name} ({t.role})\n")
        lines.append(f"{t.description}\n\n")
        lines.append("| 字段名 | 类型 | 角色 | 描述 |")
        lines.append("|--------|------|------|------|")

        for c in columns:
            role_tag = ""
            if c.role == "primary_key":
                role_tag = " [PK]"
            elif c.role == "foreign_key":
                role_tag = " [FK]"

            lines.append(
                f"| {c.name} | {c.type} | {c.role}{role_tag} | {c.description} |"
            )

        # dim_region 表追加粒度使用说明
        if t.name == "dim_region":
            lines.append("")
            lines.append(
                '> ⚠️ **dim_region 粒度说明**：region_name（大区级，取值如华东/华南/华北/华中/西南）'
                '= 用户说「地区/区域/大区」时使用；province（省级，取值如广东省/浙江省/北京市/上海市/湖北省/四川省）'
                '= 用户说「省份/省」时使用。两者为上下级关系，禁止混用。'
            )
            lines.append("")

        lines.append("")  # 表之间空一行

    result = "\n".join(lines)
    _table_schema_cache[cache_key] = result
    return result


__all__ = ["get_table_schema_tool", "clear_table_schema_cache"]
