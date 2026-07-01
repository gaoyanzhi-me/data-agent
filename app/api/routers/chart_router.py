"""图表分析 API Router v2。

提供 POST /api/chart/analyze 接口，
根据 task_id 执行 SQL 并返回 ECharts 格式的图表数据。

v2 增强：
- 支持可选 chart_config 参数（用户自定义 X轴/Y轴/筛选）
- 不传 config 则自动推断最佳配置
- 返回字段元数据 fields（供前端渲染配置面板）
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.schemas.chart_schema import ChartRequest
from app.api.schemas.result_schema import Result
from app.services.chart_service import ChartAnalysisError, ChartService

chart_router = APIRouter(
    prefix="/api/chart",
    tags=["图表分析"]
)

_chart_service = ChartService()


@chart_router.post("/analyze")
async def analyze_chart(body: ChartRequest):
    """图表分析接口 v2。

    根据 task_id 从缓存中取出 SQL，重新执行后通过规则引擎分析，
    返回可用于前端直接渲染的 ECharts 数据。

    请求体（初次请求）：
        {"task_id": "task_d4e5f6"}

    请求体（用户配置后）：
        {
            "task_id": "task_d4e5f6",
            "chart_config": {
                "x_axis": "月份",
                "category_filter": {"field": "区域", "value": "华北"},
                "y_axes": ["销售额", "利润"]
            }
        }

    响应（可图表化时）：
        {"code":200,"status":"success","data":{
            "analyzable":true,
            "fields":{...},       // 字段分类元数据（时间/分类/数值）
            "config":{...},       // 当前生效的图表配置
            "charts":{...},       // ECharts option 数据
            "query_text":"..."
        }}

    响应（不可图表化时）：
        {"code":200,"status":"success","data":{
            "analyzable":false,
            "reason":"...",
            "fields":null,
            "config":null,
            "charts":{}
        }}
    """
    try:
        chart_data = await _chart_service.analyze(
            task_id=body.task_id,
            chart_config=body.chart_config,
        )
        return Result(code=200, status="success", message="", data=chart_data).model_dump()
    except ChartAnalysisError as e:
        return Result(code=500, status="error", message=str(e), data=None).model_dump()
    except Exception as e:
        return Result(code=500, status="error", message=f"图表分析失败: {e}", data=None).model_dump()
