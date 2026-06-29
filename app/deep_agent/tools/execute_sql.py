"""execute_sql_tool - 在数据仓库中执行 SQL 查询。

输入：sql（str，待执行的 SELECT 语句）
输出：查询结果（str，Markdown 表格格式）

⚠️ 仅支持 SELECT 查询，不支持 INSERT/UPDATE/DELETE/ALTER。
执行前会先 EXPLAIN 校验语法。校验失败时自动用 LLM 修复 1 次。

注意：此工具执行前需要用户审批（interrupt_on 配置）。
"""

from __future__ import annotations

import asyncio
import re
from typing import Optional

from langchain_core.tools import tool

from app.clients.ai_clients import AIClients
from app.clients.mysql_client_manager import mysql_client_manager_dw
from app.conf.app_config import app_config
from app.conf.meta_config import get_column_cn_name_map
from app.core.context import get_progress_queue
from app.core.log import logger
from app.deep_agent.prompts import FIX_SQL_PROMPT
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


async def _push_progress(msg: str) -> None:
    """向前端推送进度消息（非阻塞）。"""
    q = get_progress_queue()
    if q is not None:
        try:
            q.put_nowait(msg)
        except asyncio.QueueFull:
            pass


async def _fix_sql_with_llm(sql: str, error: str) -> Optional[str]:
    """用 LLM 修复 SQL。

    根据错误信息调用 Main 模型修复 SQL，返回修复后的纯 SQL 字符串。
    修复失败时返回 None。

    参数：
        sql: 原始 SQL 语句
        error: MySQL 错误信息
    
    返回：
        修复后的 SQL 字符串，或 None（修复失败）
    """
    try:
        llm = AIClients.get_llm_client(
            model_name=app_config.llm.main_model_name,
            response_format=False,
            max_tokens=2048,
        )
        prompt = FIX_SQL_PROMPT.format(sql=sql, error=error)
        logger.info(f"[SQL FIX] 开始 SQL 自动修复...\n原始 SQL:\n{sql}\n错误: {error}")
        response = await llm.ainvoke(prompt)
        fixed_sql = _extract_sql(str(response.content))
        fixed_sql = fixed_sql.strip().rstrip(";")
        logger.info(f"[SQL FIX] LLM 修复结果:\n{fixed_sql}")
        return fixed_sql
    except Exception as e:
        logger.error(f"[SQL FIX] LLM SQL 修复失败: {e}")
        return None


@tool
async def execute_sql_tool(sql: str) -> str:
    """在数据仓库（dw 库）中执行 SQL 查询。

    ⚠️ 仅支持 SELECT 查询，不支持 INSERT/UPDATE/DELETE/ALTER。
    执行前会先 EXPLAIN 校验语法。校验失败时自动用 LLM 修复 1 次，修复后仍失败则返回错误。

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
        
        # 1. 校验 SQL（校验失败 → 自动修复 1 次 → 再校验）
        sql_to_execute = sql
        try:
            await repo.validate_sql(sql_to_execute)
        except Exception as e:
            logger.warning(f"[SQL FIX] SQL 校验失败，启动自动修复...")
            await _push_progress("SQL 校验失败，正在自动修复...")
            # 第一次校验失败 → LLM 修复
            fixed_sql = await _fix_sql_with_llm(sql_to_execute, str(e))
            if fixed_sql is None:
                return f"❌ SQL 校验失败，自动修复未能生成有效 SQL：{str(e)}"
            # 第二次校验
            await _push_progress("SQL 修复完成，正在重新校验...")
            try:
                await repo.validate_sql(fixed_sql)
                sql_to_execute = fixed_sql
                logger.info("[SQL FIX] SQL 修复后校验通过")
                await _push_progress("SQL 修复后校验通过")
            except Exception as e2:
                await _push_progress("SQL 二次修复后仍校验失败")
                return f"❌ SQL 校验失败，二次修复后仍错误：{str(e2)}"
        
        # 2. 执行 SQL
        try:
            results = await repo.execute_sql(sql_to_execute)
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
