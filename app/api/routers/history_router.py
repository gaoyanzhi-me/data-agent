"""History API Router — 历史对话管理接口。

提供侧边栏会话列表、会话详情、单轮对话删除功能。
所有接口统一放在独立的 history_router 中。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query as QueryParam
from sqlalchemy import select

from app.api.schemas.history_schema import (
    DeleteTaskResponse,
    DeleteSessionResponse,
    SessionDetailResponse,
    SessionListResponse,
    SessionListItem,
    TaskDetailItem,
)
from app.clients.mysql_client_manager import mysql_client_manager_meta
from app.core.log import logger
from app.models.mysql.chat_session_mysql import ChatSessionModel
from app.repositories.mysql.chat_mysql_repository import ChatMysqlRepository

history_router = APIRouter(
    prefix="/history",
    tags=["历史对话"]
)


# ============================================================
# 1. 侧边栏会话历史列表（分页）
# ============================================================

@history_router.get("/sessions_page", response_model=SessionListResponse)
async def list_sessions(
        page: int = QueryParam(1, ge=1, description="页码，从 1 开始"),
        page_size: int = QueryParam(20, ge=1, le=100, description="每页数量，最大 100"),
):
    """侧边栏会话历史列表（分页）。

    按创建时间降序排列（最新会话在最上面）。
    每个会话附带对话轮数（message_count）。

    参数：
        page: 页码（从 1 开始）
        page_size: 每页数量（1-100，默认 20）

    返回：
        {"sessions": [...], "page": 1, "page_size": 20, "total": 15}
    """
    async with mysql_client_manager_meta.session_factory() as meta_session:
        chat_repo = ChatMysqlRepository(meta_session)
        session_list, total = await chat_repo.list_sessions(page, page_size)

    return SessionListResponse(
        sessions=[SessionListItem(**s) for s in session_list],
        page=page,
        page_size=page_size,
        total=total,
    )


# ============================================================
# 2. 会话详情（task 列表）
# ============================================================

@history_router.get(
    "/session_info/{session_id}",
    response_model=SessionDetailResponse,
)
async def get_session_detail(session_id: str):
    """根据 session_id 获取会话详情。

    返回该会话下的所有 task，按创建时间升序排列（最早的在最上面）。
    每条 task 不包含 sql 和 sql_hash 字段。

    参数：
        session_id: 会话标识符（前端管理的 session_id）

    返回：
        {"session_id": "...", "title": "...", "create_time": ..., "tasks": [...]}
    """
    async with mysql_client_manager_meta.session_factory() as meta_session:
        chat_repo = ChatMysqlRepository(meta_session)

        # 先验证 session 是否存在
        exists = await chat_repo.session_exists(session_id)
        if not exists:
            raise HTTPException(status_code=404, detail="会话不存在")

        # 获取 session 基本信息
        session_result = await meta_session.execute(
            select(ChatSessionModel).where(
                ChatSessionModel.session_id == session_id
            )
        )
        session_row = session_result.scalars().first()

        # 获取 task 列表
        tasks = await chat_repo.get_tasks_by_session(session_id)

    return SessionDetailResponse(
        session_id=session_row.session_id,
        title=session_row.title,
        create_time=session_row.create_time,
        tasks=[TaskDetailItem(**t) for t in tasks],
    )


# ============================================================
# 3. 删除单轮对话
# ============================================================

@history_router.delete(
    "/delete_task/{task_id}",
    response_model=DeleteTaskResponse,
)
async def delete_task(task_id: str):
    """删除单轮对话。

    删除指定 task_id 下的所有消息（user + assistant），
    若删除后该会话无剩余消息，则同时清理 session 记录。

    幂等：task_id 不存在时返回 deleted_count=0，不抛 404。

    参数：
        task_id: 任务 ID

    返回：
        {"status": "deleted", "deleted_count": 2, "session_cleaned": false}
    """
    async with mysql_client_manager_meta.session_factory() as meta_session:
        async with meta_session.begin():
            chat_repo = ChatMysqlRepository(meta_session)
            deleted_count, session_cleaned = await chat_repo.delete_by_task_id(task_id)

    logger.info(
        "删除单轮对话 task_id={} deleted_count={} session_cleaned={}",
        task_id, deleted_count, session_cleaned,
    )

    return DeleteTaskResponse(
        status="deleted",
        deleted_count=deleted_count,
        session_cleaned=session_cleaned,
    )


# ============================================================
# 4. 删除整个会话
# ============================================================

@history_router.delete(
    "/delete_session/{session_id}",
    response_model=DeleteSessionResponse,
)
async def delete_session(session_id: str):
    """删除整个会话历史。

    删除指定 session_id 下的所有消息和会话记录本身。
    幂等：session 不存在时返回 deleted_message_count=0，不抛 404。

    参数：
        session_id: 会话标识符

    返回：
        {"status": "deleted", "deleted_message_count": 6}
    """
    async with mysql_client_manager_meta.session_factory() as meta_session:
        async with meta_session.begin():
            chat_repo = ChatMysqlRepository(meta_session)
            deleted_msg_count, existed = await chat_repo.delete_session(session_id)

    logger.info(
        "删除会话 session_id={} deleted_message_count={} existed={}",
        session_id, deleted_msg_count, existed,
    )

    return DeleteSessionResponse(
        status="deleted",
        deleted_message_count=deleted_msg_count,
    )
