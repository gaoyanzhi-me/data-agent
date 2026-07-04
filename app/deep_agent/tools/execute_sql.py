"""execute_sql_tool - 在数据仓库中执行 SQL 查询。

输入：sql（str，待执行的 SELECT 语句）
输出：查询状态字符串（str），实际数据通过进程级缓存传递给 QueryService

⚠️ 仅支持 SELECT 查询，不支持 INSERT/UPDATE/DELETE/ALTER。
执行前会先 EXPLAIN 校验语法。校验失败时自动用 LLM 修复 1 次。

改造（Phase 2）：
- 移除 Markdown 表格格式化
- 加入 COUNT(*) 获取总行数
- 加入 LIMIT 20 获取首页数据
- 写入进程级缓存 _result_cache，供 QueryService 跨函数读取
- 返回简短状态字符串给 LLM

Phase 5 人在回路：
- 由 deepagents HumanInTheLoopMiddleware + interrupt_on 实现
- execute_sql 被调用前自动中断，QueryService 通过 agent.get_state() 检测
- 前端弹窗确认后，QueryService 以 Command(resume=...) 恢复执行
"""

from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Optional

from langchain_core.tools import tool


def _to_json_safe(value: Any) -> Any:
    """将 MySQL 结果中的非 JSON 兼容类型转换为 JSON 安全类型。

    前端只做展示，不做数值运算，所以：
    - Decimal → str：保留原始精度，零丢失（如 "132", "12345.67", "0.10"）
    - date/datetime/time → 中文化格式（date: YYYY-MM-DD, datetime: YYYY-MM-DD HH:MM:SS, time: HH:MM:SS）
    - bytes → utf-8 解码字符串（失败时回退 repr）
    - 其他类型保持不变
    """
    if value is None:
        return None
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d %H:%M:%S')
    if isinstance(value, date):
        return value.strftime('%Y-%m-%d')
    if isinstance(value, time):
        return value.strftime('%H:%M:%S')
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return repr(value)
    return value


def _normalize_rows(rows: list[dict]) -> list[dict]:
    """遍历结果行，将每个字段值转为 JSON 兼容类型。"""
    normalized: list[dict] = []
    for row in rows:
        normalized.append({k: _to_json_safe(v) for k, v in row.items()})
    return normalized

from app.clients.ai_clients import AIClients
from app.clients.mysql_client_manager import mysql_client_manager_dw
from app.conf.app_config import app_config
from app.core.context import get_progress_queue, get_request_id
from app.core.log import logger
from app.deep_agent.prompts import FIX_SQL_PROMPT
from app.repositories.mysql.dw_mysql_repository import DwMySQLRepository
from skills.nl2sql.scripts.sql_rules import check_non_select_statement

# ============================================================
# 进程级缓存 — execute_sql 结果 → QueryService._map_event 读取
# ============================================================

_result_cache: dict[int, dict] = {}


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

    返回（给 LLM）：
        简短状态字符串（如 "✅ 查询成功，返回 156 行"）
    实际查询数据通过进程级缓存 _result_cache 传递给 QueryService。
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

        # 2. 获取总行数
        try:
            count_sql = f"SELECT COUNT(*) AS total FROM ({sql_to_execute}) AS _cnt"
            count_result = await repo.execute_sql(count_sql)
            total = count_result[0]["total"]
        except Exception as e:
            return f"❌ COUNT(*) 执行失败：{str(e)}"

        # 4. 执行 SQL + LIMIT 20（首页数据）
        try:
            page_sql = f"SELECT * FROM ({sql_to_execute}) AS _p LIMIT 20"
            first_page = await repo.execute_sql(page_sql)
        except Exception as e:
            return f"❌ SQL 执行失败：{str(e)}"

    # 5. 写入进程级缓存（供 QueryService._map_event 读取）
    # ⚠️ 必须做 JSON 类型归一化：MySQL DECIMAL 列返回 Decimal 类型，
    #   直接 json.dumps 会抛 TypeError，导致前端 SSE 推送失败并卡住。
    request_id = get_request_id()
    _result_cache[request_id] = {
        "data": _normalize_rows(first_page),
        "total": int(total) if isinstance(total, Decimal) else total,
        "sql": sql_to_execute,  # 保存给 QueryService 写 chat_message 用
    }

    # 4. 返回状态字符串给 LLM
    return f"✅ 查询成功，返回 {total} 行"


def get_result_cache(request_id: int) -> dict | None:
    """取出进程级缓存的查询结果（QueryService 调用，用后即删）。

    返回：
        {"data": [...], "total": int, "sql": str} 或 None
    """
    return _result_cache.pop(request_id, None)


__all__ = ["execute_sql_tool", "get_result_cache"]
