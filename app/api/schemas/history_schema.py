"""history_schema — 历史对话 API 的请求和响应模型。

为侧边栏会话列表、会话详情、单轮删除等接口提供 Pydantic 校验。
"""

from __future__ import annotations

from pydantic import BaseModel, Field


# ---- 侧边栏会话列表 ----

class SessionListItem(BaseModel):
    """侧边栏单条会话摘要。"""

    session_id: str = Field(..., description="会话标识符（前端管理）")
    title: str = Field(..., description="会话标题（首次用户问题）")
    create_time: int = Field(..., description="创建时间（Unix 时间戳秒）")
    message_count: int = Field(..., description="对话轮数（user 消息数量）")


class SessionListResponse(BaseModel):
    """分页会话列表响应。"""

    sessions: list[SessionListItem] = Field(default_factory=list, description="会话列表")
    page: int = Field(..., description="当前页码")
    page_size: int = Field(..., description="每页数量")
    total: int = Field(..., description="会话总数")


# ---- 会话详情 ----

class TaskDetailItem(BaseModel):
    """会话中单条消息的摘要信息。

    包含 user 和 assistant 两种角色的消息。
    assistant 消息不包含 sql_text 和 sql_hash，但保留 task_id 占位，
    前端可通过 assistant 的 task_id 调用 /api/query/page 获取 SQL 数据。
    """

    task_id: str = Field(..., description="任务 ID")
    role: str = Field(..., description="角色：user 或 assistant")
    query_text: str | None = Field(None, description="用户自然语言问题（role=user 时有值）")
    create_time: int = Field(..., description="创建时间（Unix 时间戳秒）")
    error: str | None = Field(None, description="错误信息（role=assistant 且失败时有值）")
    row_count: int | None = Field(None, description="结果总行数（role=assistant 且成功时有值）")


class SessionDetailResponse(BaseModel):
    """会话详情响应。"""

    session_id: str = Field(..., description="会话标识符")
    title: str = Field(..., description="会话标题")
    create_time: int = Field(..., description="会话创建时间（Unix 时间戳秒）")
    tasks: list[TaskDetailItem] = Field(default_factory=list, description="对话列表（按时间升序）")


# ---- 删除单轮对话 ----

class DeleteTaskResponse(BaseModel):
    """删除单轮对话的响应。"""

    status: str = Field(..., description="操作状态")
    deleted_count: int = Field(..., description="删除的 chat_message 行数")
    session_cleaned: bool = Field(..., description="是否同时清理了空会话")


# ---- 删除整个会话 ----

class DeleteSessionResponse(BaseModel):
    """删除整个会话的响应。"""

    status: str = Field(..., description="操作状态")
    deleted_message_count: int = Field(..., description="删除的 chat_message 行数")
