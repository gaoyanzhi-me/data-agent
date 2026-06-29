"""get_table_schema_tool - 获取数据库表结构信息。

输入：table_name（str，可选）
输出：表结构信息（str，Markdown 格式）

不指定 table_name 时返回所有可用表列表。
指定 table_name 时返回该表的完整字段定义。
"""

from __future__ import annotations

from langchain_core.tools import tool

from app.clients.mysql_client_manager import mysql_client_manager_meta
from app.repositories.mysql.meta_mysql_repository import MetaMysqlRepository


@tool
async def get_table_schema_tool(table_name: str = "") -> str:
    """获取数据表结构信息。

    用于查看数据库中可用的表和字段定义。
    
    不指定 table_name 时返回所有可用表及其描述。
    指定 table_name 时返回该表的完整字段定义（字段名、类型、主键/外键、描述）。

    参数：
        table_name: 表名（可选）。不提供时列出所有表。
    """
    # 确保 MySQL 连接已初始化
    if mysql_client_manager_meta.session_factory is None:
        mysql_client_manager_meta.init()

    # 从 session_factory 获取 session
    async with mysql_client_manager_meta.session_factory() as session:
        repo = MetaMysqlRepository(session)

        try:
            tables = await repo.get_all_tables()
        except ConnectionError as e:
            return f"[ERROR] MySQL meta 库连接失败，无法获取表结构: {e}"
        except Exception as e:
            return f"[ERROR] 获取表列表异常: {type(e).__name__}: {e}"
    
    if not table_name:
        # 返回所有表列表
        lines = ["## 可用数据表\n"]
        for t in tables:
            lines.append(f"### {t.name} ({t.role})\n{t.description}\n")
        return "\n".join(lines)
    
    # 查找指定表
    target_table = None
    for t in tables:
        if t.name == table_name:
            target_table = t
            break
    
    if not target_table:
        available = ", ".join([t.name for t in tables])
        return f"未找到表 '{table_name}'。可用表：{available}"
    
    # 需要新的 session 来查询 columns
    async with mysql_client_manager_meta.session_factory() as session:
        repo = MetaMysqlRepository(session)
        try:
            columns = await repo.get_columns_by_table(target_table.id)
        except Exception as e:
            return f"[ERROR] 获取表 '{table_name}' 的字段信息异常: {type(e).__name__}: {e}"
    
    # 格式化为 Markdown 表格
    lines = [
        f"## 表: {target_table.name} ({target_table.role})\n",
        f"{target_table.description}\n\n",
        "| 字段名 | 类型 | 角色 | 描述 |",
        "|--------|------|------|------|",
    ]
    
    for c in columns:
        role_tag = ""
        if c.role == "primary_key":
            role_tag = " [PK]"
        elif c.role == "foreign_key":
            role_tag = " [FK]"
        
        lines.append(
            f"| {c.name} | {c.type} | {c.role}{role_tag} | {c.description} |"
        )
    
    return "\n".join(lines)


__all__ = ["get_table_schema_tool"]
