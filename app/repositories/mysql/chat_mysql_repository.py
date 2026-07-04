"""chat_mysql_repository — 会话与对话数据访问层。

操作 meta 库中的 chat_session 和 chat_message 两张表。
支持对话保存、按 session 查询、按 task_id 取 SQL、row_count 更新。
"""

from __future__ import annotations

import time
from uuid import uuid4

from sqlalchemy import delete, func, select, update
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

    async def get_user_query_by_task_id(self, task_id: str) -> str | None:
        """根据 task_id 获取同组 user 消息的 query_text。

        用于图表分析接口把"用户原始问题"返回给前端展示标题。
        """
        result = await self.session.execute(
            select(ChatMessageModel.query_text).where(
                ChatMessageModel.task_id == task_id,
                ChatMessageModel.role == "user",
            )
        )
        return result.scalars().first()

    async def get_cached_sql(self, query_text: str) -> str | None:
        """查找与给定问题文本完全相同的、成功执行过的历史 SQL。

        用于 L1 精确查询缓存：同一问题直接复用 SQL，跳过 Agent 流程。

        Args:
            query_text: 用户原始查询文本

        Returns:
            最近一次成功执行的 SQL；如果没有则返回 None。
        """
        result = await self.session.execute(
            select(ChatMessageModel.sql_text).where(
                ChatMessageModel.query_text == query_text,
                ChatMessageModel.role == "assistant",
                ChatMessageModel.sql_text.isnot(None),
                ChatMessageModel.sql_text != "",
                (ChatMessageModel.error.is_(None)) | (ChatMessageModel.error == ""),
            ).order_by(ChatMessageModel.create_time.desc()).limit(1)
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
        sql_text: str | None,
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

        # 3. 插入 assistant 消息（create_time +1s，避免与 user 时间碰撞导致排序错乱）
        self.session.add(ChatMessageModel(
            id=str(uuid4()),
            session_id=session_id,
            task_id=task_id,
            role="assistant",
            query_text=user_query,  # 冗余存储，供 L1 缓存查询直接命中
            sql_text=sql_text,
            sql_hash=sql_hash,
            error=error,
            row_count=row_count,
            create_time=now + 1,
        ))

    async def save_empty_session(self, session_id: str, title: str) -> None:
        """预保存 chat_session 行（在消息尚未准备好时调用）。

        用于新会话场景：SSE 结果下发前 session 已入库，前端刷新侧边栏能立即看到。
        幂等：session 已存在时跳过。
        """
        now = int(time.time())
        result = await self.session.execute(
            select(ChatSessionModel.id).where(ChatSessionModel.session_id == session_id)
        )
        if result.scalars().first() is None:
            self.session.add(ChatSessionModel(
                id=str(uuid4()),
                session_id=session_id,
                title=title[:500],
                create_time=now,
            ))

    async def session_exists(self, session_id: str) -> bool:
        """检查 session 是否已存在（按 session_id 查询，非主键 id）。"""
        result = await self.session.execute(
            select(ChatSessionModel.id).where(ChatSessionModel.session_id == session_id)
        )
        return result.scalars().first() is not None

    # ---- 历史对话 API 专用方法 ----

    async def list_sessions(self, page: int, page_size: int) -> tuple[list[dict], int]:
        """分页列出会话，按 create_time DESC 排序。

        每个会话附带 message_count（user 消息数量）。
        返回 (session_list, total)。
        """
        # 总数
        total_result = await self.session.execute(
            select(func.count()).select_from(ChatSessionModel)
        )
        total = total_result.scalar()

        # 分页查询：LEFT JOIN chat_message 统计 user 消息数
        subq = (
            select(
                ChatMessageModel.session_id,
                func.count().label("msg_count"),
            )
            .where(ChatMessageModel.role == "user")
            .group_by(ChatMessageModel.session_id)
            .subquery()
        )
        offset = (page - 1) * page_size
        result = await self.session.execute(
            select(
                ChatSessionModel.session_id,
                ChatSessionModel.title,
                ChatSessionModel.create_time,
                func.coalesce(subq.c.msg_count, 0).label("message_count"),
            )
            .outerjoin(subq, ChatSessionModel.session_id == subq.c.session_id)
            .order_by(ChatSessionModel.create_time.desc())
            .limit(page_size)
            .offset(offset)
        )
        rows = result.all()
        sessions = [
            {
                "session_id": row.session_id,
                "title": row.title,
                "create_time": row.create_time,
                "message_count": row.message_count,
            }
            for row in rows
        ]
        return sessions, total

    async def get_tasks_by_session(self, session_id: str) -> list[dict]:
        """按 session_id 获取所有消息列表，按 create_time ASC 排序。

        返回所有 user 和 assistant 消息。
        assistant 消息不包含 sql_text 和 sql_hash，但保留 task_id 占位，
        方便前端通过 assistant 的 task_id 调用分页接口获取 SQL 数据。
        """
        result = await self.session.execute(
            select(ChatMessageModel)
            .where(ChatMessageModel.session_id == session_id)
            .order_by(ChatMessageModel.create_time.asc())
        )
        messages = result.scalars().all()

        tasks = []
        for msg in messages:
            is_user = msg.role == "user"
            tasks.append({
                "task_id": msg.task_id,
                "role": msg.role,
                "create_time": msg.create_time,
                "query_text": msg.query_text if is_user else None,
                "error": None if is_user else msg.error,
                "row_count": None if is_user else msg.row_count,
            })

        return tasks

    async def delete_by_task_id(self, task_id: str) -> tuple[int, bool]:
        """删除 task_id 下的所有消息（user + assistant）。

        如果删除后该 session 无剩余消息，则同时清理 chat_session 记录。
        返回 (deleted_count, session_cleaned)。
        幂等：task_id 不存在时返回 (0, False)。
        """
        # 先查出该 task_id 对应的 session_id
        probe = await self.session.execute(
            select(ChatMessageModel.session_id).where(
                ChatMessageModel.task_id == task_id
            ).limit(1)
        )
        session_id = probe.scalars().first()

        # 删除所有匹配 task_id 的消息
        del_result = await self.session.execute(
            delete(ChatMessageModel).where(ChatMessageModel.task_id == task_id)
        )
        deleted_count = del_result.rowcount

        session_cleaned = False
        if session_id and deleted_count > 0:
            # 检查该 session 是否还有剩余消息
            remain_result = await self.session.execute(
                select(func.count()).select_from(ChatMessageModel).where(
                    ChatMessageModel.session_id == session_id
                )
            )
            remaining = remain_result.scalar()
            if remaining == 0:
                await self.session.execute(
                    delete(ChatSessionModel).where(
                        ChatSessionModel.session_id == session_id
                    )
                )
                session_cleaned = True

        return deleted_count, session_cleaned

    async def delete_session(self, session_id: str) -> tuple[int, bool]:
        """删除整个会话及其所有消息。

        先删 chat_message，再删 chat_session。
        返回 (deleted_message_count, session_existed)。
        幂等：session 不存在时返回 (0, False)。
        """
        # 先检查 session 是否存在
        probe = await self.session.execute(
            select(ChatSessionModel.id).where(
                ChatSessionModel.session_id == session_id
            )
        )
        if probe.scalars().first() is None:
            return 0, False

        # 删除该 session 的所有消息
        msg_result = await self.session.execute(
            delete(ChatMessageModel).where(
                ChatMessageModel.session_id == session_id
            )
        )
        deleted_msg_count = msg_result.rowcount

        # 删除 session 自身
        await self.session.execute(
            delete(ChatSessionModel).where(
                ChatSessionModel.session_id == session_id
            )
        )

        return deleted_msg_count, True
