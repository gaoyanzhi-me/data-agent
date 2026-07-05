"""get_sql_by_task_id_tool - 根据 task_id 查历史 SQL。

输入：task_id（字符串）
输出：对应的 SQL 文本（str）

用于 L2 缓存：AGENTS-*.md 只存 task_id，LLM 通过此工具从
chat_message 表获取完整 SQL，再传递给 sql-generator 作为参考。
"""

from __future__ import annotations

from langchain_core.tools import tool

from app.clients.mysql_client_manager import mysql_client_manager_meta
from app.repositories.mysql.chat_mysql_repository import ChatMysqlRepository


@tool
async def get_sql_by_task_id_tool(task_id: str) -> str:
    """根据 task_id 查询历史 SQL。

    从 chat_message 表获取对应 task_id 的 assistant 消息，
    返回其中保存的 SQL 文本。

    仅在 L2 缓存命中时使用：当从 /memories/AGENTS-*.md 中找到匹配的
    历史查询记录后，调用此工具获取对应的完整 SQL，作为 sql-generator
    的参考模板。

    Args:
        task_id: 查询任务 ID（来自 AGENTS-*.md 的历史记录）
    """
    # 确保 MySQL meta 连接已初始化
    if mysql_client_manager_meta.session_factory is None:
        mysql_client_manager_meta.init()

    async with mysql_client_manager_meta.session_factory() as session:
        repo = ChatMysqlRepository(session)
        msg = await repo.get_by_task_id(task_id)

    if msg is None:
        return f"[错误] task_id={task_id} 不存在或未找到对应 SQL"

    if not msg.sql_text:
        return f"[错误] task_id={task_id} 的记录中 SQL 为空"

    return msg.sql_text


__all__ = ["get_sql_by_task_id_tool"]
