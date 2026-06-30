from typing import Any, List, Dict

from pydantic import BaseModel, Field


class Result(BaseModel):
    code: int = Field(default=200, description="状态码")
    status: str = Field(default="success", description="状态")
    message: str = Field(default="", description="提示信息")
    data: Any = Field(description="数据")


class PageResult(BaseModel):
    total: int = Field(default=0, description="总记录数")
    page: int = Field(default=1, description="当前页码")
    page_size: int = Field(default=10, description="每页条数")
    total_pages: int = Field(default=1, description="总页数")
    items: List[Dict[str, Any]] = Field(default_factory=list, description="当前页数据列表")
