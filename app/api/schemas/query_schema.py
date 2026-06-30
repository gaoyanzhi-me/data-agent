# 负责定义查询接口请求体结构
from typing import Optional

from pydantic import BaseModel, Field


class QuerySchema(BaseModel):
    query: str = Field(..., description="用户自然语言问题")
    session_id: Optional[str] = Field(
        default=None,
        description="会话ID。首次查询不传，后端自动生成；后续同一会话查询传入以归入同一会话",
    )
