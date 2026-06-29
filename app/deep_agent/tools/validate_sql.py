"""validate_sql_tool - 使用 EXPLAIN 校验 SQL 语法。

输入：sql（str，待校验的 SQL 语句）
输出：校验结果（str，Markdown 格式）

在生成 SQL 后、执行前调用此工具进行语法检查。
"""

from __future__ import annotations

import re

from langchain_core.tools import tool

from app.clients.mysql_client_manager import mysql_client_manager_dw
from app.repositories.mysql.dw_mysql_repository import DwMySQLRepository
from skills.nl2sql.scripts.sql_rules import check_non_select_statement


def _extract_sql(text: str) -> str:
    """从 LLM 输出中提取纯 SQL 语句。"""
    text = text.strip()
    m = re.search(r'```sql\s*\n?(.*?)\n?\s*```', text, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    m = re.search(r'```\s*\n?(.*?)\n?\s*```', text, re.DOTALL)
    if m:
        return m.group(1).strip()
    return text


@tool
async def validate_sql_tool(sql: str) -> str:
    """使用 EXPLAIN 校验 SQL 语法并返回执行计划概要。

    在生成 SQL 后、执行前调用此工具进行语法检查。
    如果 SQL 语法错误，会返回错误信息。
    如果 SQL 语法正确，会返回执行计划概要。

    参数：
        sql: 待校验的 SQL 语句
    """
    # 从可能的 markdown 代码块中提取纯 SQL
    sql = _extract_sql(sql)
    # 清理尾部多余字符
    sql = sql.strip().rstrip(";")
    
    # 安全检查：只允许只读查询（SELECT/WITH/EXPLAIN/SHOW/DESCRIBE）
    violation = check_non_select_statement(sql)
    if violation:
        return f"❌ SQL 校验失败：{violation.message}"
    
    # 确保 MySQL 连接已初始化
    if mysql_client_manager_dw.session_factory is None:
        mysql_client_manager_dw.init()
    
    # 从 session_factory 获取 session
    async with mysql_client_manager_dw.session_factory() as session:
        repo = DwMySQLRepository(session)
        
        try:
            # 调用 EXPLAIN
            await repo.validate_sql(sql)
            
            # 获取执行计划详情
            from sqlalchemy import text
            result = await session.execute(text(f"EXPLAIN {sql}"))
            plan = result.fetchall()
            
            # 格式化执行计划
            lines = ["✅ SQL 语法校验通过\n", "## 执行计划\n"]
            
            if plan:
                # 获取列名
                columns = result.keys()
                lines.append("| " + " | ".join(columns) + " |")
                lines.append("|" + "|".join(["---"] * len(columns)) + "|")
                
                for row in plan:
                    lines.append("| " + " | ".join(str(v) for v in row) + " |")
            else:
                lines.append("无执行计划详情")
            
            return "\n".join(lines)
        
        except Exception as e:
            return f"❌ SQL 校验失败：{str(e)}"


__all__ = ["validate_sql_tool"]
