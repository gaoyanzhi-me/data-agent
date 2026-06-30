"""chat_mysql_repository — 会话与对话数据访问层。

操作 meta 库中的 chat_session 和 chat_message 两张表。
支持对话保存、按 session 查询、按 task_id 取 SQL、row_count 更新。
"""

from __future__ import annotations

import time
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.mysql.chat_message_mysql import ChatMessageModel
from app.models.mysql.chat_session_mysql import ChatSessionModel


class ChatMysqlRepository:
    """会话与对话 Repository。

    操作 meta 库的 chat_session / chat_message 表。
    接收 AsyncSession（由 meta 库的 session_factory 创建）。
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    # ---- 读操作 ----

    async def get_by_task_id(self, task_id: str) -> ChatMessageModel | None:
        """根据 task_id 获取 assistant 角色的消息记录。

        返回 None 表示 task_id 不存在。
        """
        result = await self.session.execute(
            select(ChatMessageModel).where(
                ChatMessageModel.task_id == task_id,
                ChatMessageModel.role == "assistant",
            )
        )
        return result.scalars().first()

    async def count_by_session(self, session_id: str) -> int:
        """统计指定会话中 user 角色的消息数量。

        用于对话数量限制检查（上限 10 组对话 = 20 条 user 消息）。
        """
        result = await self.session.execute(
            select(ChatMessageModel).where(
                ChatMessageModel.session_id == session_id,
                ChatMessageModel.role == "user",
            )
        )
        return len(result.scalars().all())

    # ---- 写操作 ----

    async def update_row_count(self, task_id: str, new_count: int) -> None:
        """更新指定 task_id 的 row_count。

        分页接口检测到 total 变化时调用。
        """
        await self.session.execute(
            update(ChatMessageModel)
            .where(
                ChatMessageModel.task_id == task_id,
                ChatMessageModel.role == "assistant",
            )
            .values(row_count=new_count)
        )

    async def save_conversation(
        self,
        session_id: str,
        task_id: str,
        user_query: str,
        sql: str | None,
        sql_hash: str | None,
        error: str | None,
        row_count: int | None,
    ) -> None:
        """单事务插入 user + assistant 两条消息。

        同时幂等创建 chat_session（如果不存在）。

        注意：调用方负责管理事务（在 async with session.begin() 内调用）。
        """
        now = int(time.time())

        # 1. 幂等创建 session（session_id 是 UNIQUE 约束，非主键，需用 select 查询）
        result = await self.session.execute(
            select(ChatSessionModel).where(ChatSessionModel.session_id == session_id)
        )
        existing = result.scalars().first()
        if existing is None:
            self.session.add(ChatSessionModel(
                id=str(uuid4()),
                session_id=session_id,
                title=user_query[:500],
                create_time=now,
            ))

        # 2. 插入 user 消息
        self.session.add(ChatMessageModel(
            id=str(uuid4()),
            session_id=session_id,
            task_id=task_id,
            role="user",
            query_text=user_query,
            create_time=now,
        ))

        # 3. 插入 assistant 消息
        self.session.add(ChatMessageModel(
            id=str(uuid4()),
            session_id=session_id,
            task_id=task_id,
            role="assistant",
            sql=sql,
            sql_hash=sql_hash,
            error=error,
            row_count=row_count,
            create_time=now,
        ))

    async def session_exists(self, session_id: str) -> bool:
        """检查 session 是否已存在（按 session_id 查询，非主键 id）。"""
        result = await self.session.execute(
            select(ChatSessionModel.id).where(ChatSessionModel.session_id == session_id)
        )
        return result.scalars().first() is not None
