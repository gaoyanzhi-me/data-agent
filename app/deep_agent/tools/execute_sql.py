"""execute_sql_tool - 在数据仓库中执行 SQL 查询。

输入：sql（str，待执行的 SELECT 语句）
输出：查询结果（str，Markdown 表格格式）

⚠️ 仅支持 SELECT 查询，不支持 INSERT/UPDATE/DELETE/ALTER。
执行前会先 EXPLAIN 校验语法。

注意：此工具执行前需要用户审批（interrupt_on 配置）。
"""

from __future__ import annotations

import re

from langchain_core.tools import tool

from app.clients.mysql_client_manager import mysql_client_manager_dw
from app.conf.meta_config import get_column_cn_name_map
from app.core.log import logger
from app.repositories.mysql.dw_mysql_repository import DwMySQLRepository
from skills.nl2sql.scripts.sql_rules import check_non_select_statement


def _extract_sql(text: str) -> str:
    """从 LLM 输出中提取纯 SQL 语句。

    处理以下情况：
    - ```sql ... ```  markdown 代码块（带语言标注）
    - ``` ... ```  markdown 代码块（无语言标注）
    - 裸 SQL 语句
    """
    # 打印传入的sql语句信息
    logger.info(f"传入的sql语句信息: {text}")
    text = text.strip()
    # 尝试匹配 ```sql ... ``` 代码块
    m = re.search(r'```sql\s*\n?(.*?)\n?\s*```', text, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    # 尝试匹配 ``` ... ``` 代码块
    m = re.search(r'```\s*\n?(.*?)\n?\s*```', text, re.DOTALL)
    if m:
        return m.group(1).strip()
    return text


@tool
async def execute_sql_tool(sql: str) -> str:
    """在数据仓库（dw 库）中执行 SQL 查询。

    ⚠️ 仅支持 SELECT 查询，不支持 INSERT/UPDATE/DELETE/ALTER。
    执行前会先 EXPLAIN 校验语法。
    
    注意：此工具执行前需要用户审批。

    参数：
        sql: 待执行的 SELECT SQL 语句
    """
    # 从可能的 markdown 代码块中提取纯 SQL
    sql = _extract_sql(sql)
    # 清理尾部多余字符
    sql = sql.strip().rstrip(";")
    
    # 安全检查：只允许只读查询（SELECT/WITH/EXPLAIN/SHOW/DESCRIBE）
    violation = check_non_select_statement(sql)
    if violation:
        return f"❌ 错误：{violation.message}。{violation.suggestion or ''}"
    
    # 确保 MySQL 连接已初始化
    if mysql_client_manager_dw.session_factory is None:
        mysql_client_manager_dw.init()
    
    # 从 session_factory 获取 session
    async with mysql_client_manager_dw.session_factory() as session:
        repo = DwMySQLRepository(session)
        
        # 1. 先校验 SQL
        try:
            await repo.validate_sql(sql)
        except Exception as e:
            return f"❌ SQL 校验失败，未执行：{str(e)}"
        
        # 2. 执行 SQL
        try:
            results = await repo.execute_sql(sql)
        except Exception as e:
            return f"❌ SQL 执行失败：{str(e)}"
    
    # 3. 格式化结果
    if not results:
        return "查询成功，但无结果返回（空结果集）。"
    
    # 限制返回行数
    max_rows = 50
    if len(results) > max_rows:
        results = results[:max_rows]
        truncated = True
    else:
        truncated = False
    
    # 格式化为 Markdown 表格（列头使用中文显示名）
    columns = list(results[0].keys())
    cn_map = get_column_cn_name_map()
    cn_columns = [cn_map.get(c, c) for c in columns]
    
    lines = [
        f"✅ 查询成功，返回 {len(results)} 行",
        "",
        "| " + " | ".join(cn_columns) + " |",
        "|" + "|".join(["---"] * len(cn_columns)) + "|",
    ]
    
    for row in results:
        # 截断过长的字段值
        formatted_row = []
        for c in columns:
            val = str(row[c])
            if len(val) > 50:
                val = val[:47] + "..."
            # 转义 Markdown 表格特殊字符
            val = val.replace("|", "\\|").replace("\n", " ")
            formatted_row.append(val)
        
        lines.append("| " + " | ".join(formatted_row) + " |")
    
    if truncated:
        lines.append("")
        lines.append(f"*（结果已截断，仅显示前 {max_rows} 行。总结果数：{len(results)}）*")
    
    return "\n".join(lines)


__all__ = ["execute_sql_tool"]
