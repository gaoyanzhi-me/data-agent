"""图表分析 API Router。

提供 POST /api/query/analyze 接口，
根据 task_id 执行 SQL 并返回 ECharts 格式的图表数据。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.schemas.chart_schema import ChartRequest, ChartResponse
from app.api.schemas.result_schema import Result
from app.services.chart_service import ChartAnalysisError, ChartService

chart_router = APIRouter(
    prefix="/chart",
    tags=["图表分析"]
)

_chart_service = ChartService()


@chart_router.post("/analyze")
async def analyze_chart(body: ChartRequest):
    """图表分析接口。

    根据 task_id 从缓存中取出 SQL，重新执行后通过规则引擎分析，
    返回可用于前端直接渲染的 ECharts 数据。

    请求体：
        {"task_id": "task_d4e5f6"}

    响应（可图表化时）：
        {"code":200,"status":"success","message":"","data":{"analyzable":true,"charts":{...}}}

    响应（不可图表化时）：
        {"code":200,"status":"success","message":"","data":{"analyzable":false,"reason":"...","charts":{}}}
    """
    try:
        chart_data = await _chart_service.analyze(body.task_id)
        return Result(code=200, status="success", message="", data=chart_data).model_dump()
    except ChartAnalysisError as e:
        return Result(code=500, status="error", message=str(e), data=None).model_dump()
    except Exception as e:
        return Result(code=500, status="error", message=f"图表分析失败: {e}", data=None).model_dump()
