from sqlalchemy import BigInteger, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.mysql.base import Base


class ChatMessageModel(Base):
    __tablename__ = "chat_message"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        comment="UUID 主键",
    )
    session_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="所属会话",
    )
    task_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="任务ID（分页/图表接口的查询键）",
    )
    role: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        comment="角色：user 或 assistant",
    )
    query_text: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="用户自然语言问题（role=user 时）",
    )
    sql_text: Mapped[str | None] = mapped_column(
        "sql_text",
        Text,
        nullable=True,
        comment="生成的 SQL（role=assistant 时）",
    )
    sql_hash: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        comment="SQL 的 SHA256 值（防篡改校验）",
    )
    error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="错误信息（role=assistant 失败时）",
    )
    row_count: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="结果总行数",
    )
    create_time: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        comment="创建时间（Unix时间戳秒）",
    )
