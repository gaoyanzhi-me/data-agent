from sqlalchemy import BigInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.mysql.base import Base


class ChatSessionModel(Base):
    __tablename__ = "chat_session"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        comment="UUID 主键",
    )
    session_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        comment="会话标识符（前端管理）",
    )
    title: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        comment="会话标题（首次用户问题）",
    )
    create_time: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        comment="创建时间（Unix时间戳秒）",
    )
