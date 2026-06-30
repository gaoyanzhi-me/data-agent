"""图表分析接口 Schema 定义。"""

from typing import Optional

from pydantic import BaseModel, Field


class ChartRequest(BaseModel):
    """图表分析请求体。"""
    task_id: str = Field(..., description="查询任务 ID（来自 SSE result.task_id）")


class ChartResponse(BaseModel):
    """图表分析响应体。"""
    analyzable: bool = Field(..., description="是否可图表化")
    reason: Optional[str] = Field(None, description="不可图表化时的原因说明")
    charts: dict = Field(default_factory=dict, description="可用的图表配置（键为图表类型名）")
    query_text: Optional[str] = Field(None, description="当前任务对应的用户原始问题")
