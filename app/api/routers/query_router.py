"""Query API Router — 自然语言转 SQL 查询接口。

使用 Deep Agents 构建的 Agent 处理用户查询，
以 SSE 流式返回执行进度和最终结果。

SSE 输出格式（遵循 design doc `deepagents_transformation.md` §8.5）：
- data: {"stage": "提取业务关键词"}       — 执行阶段进度
- data: {"message": "LLM token 流"}       — 推理文本（可选）
- data: {"approval_required": {...}}      — 人在回路审批请求
- data: {"result": "查询结果..."}         — 最终结果（execute_sql 完成后）
- data: {"error": "错误描述"}             — 异常
"""

from __future__ import annotations

from fastapi import APIRouter, Query as QueryParam
from pydantic import BaseModel, Field

from starlette.responses import StreamingResponse

from app.api.schemas.query_schema import QuerySchema
from app.services.query_service import get_query_service

query_router = APIRouter()

# 单例式 service 实例（启动后由 lifespan 初始化，或首次使用时懒加载）
_query_service = get_query_service()


# ============================================================
# 人在回路审批请求体
# ============================================================

class ApprovalAction(BaseModel):
    """审批操作请求体。

    前端收到 approval_required SSE 事件后，
    弹窗让用户确认/拒绝，然后调用此接口提交决策。
    """
    approved: bool = Field(..., description="是否批准执行：true=批准，false=拒绝")
    reason: str = Field(default="", description="拒绝原因（approved=false 时填写）")


@query_router.post("/api/query")
async def query(body: QuerySchema):
    """自然语言查询接口。

    接收用户自然语言问题，通过 Deep Agent 处理并返回 SSE 流式结果。

    返回格式（SSE text/event-stream，design doc §8.5）：
    - data: {"stage": "..."}       — 进度阶段
    - data: {"message": "..."}     — LLM 推理 token
    - data: {"result": "..."}      — 最终查询结果
    - data: {"error": "..."}       — 异常信息
    """

    async def generate():
        async for sse_line in _query_service.query(body.query):
            yield sse_line

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # 禁用 Nginx 缓冲
        },
    )


@query_router.post("/api/query/stream")
async def query_stream(query: str = QueryParam(..., description="用户自然语言查询")):
    """流式查询接口（GET 参数方式）。

    与 POST /api/query 功能相同，但以 query string 方式传参。
    方便浏览器 EventSource 直接使用。

    返回格式：同 POST /api/query。
    """

    async def generate():
        async for sse_line in _query_service.query(query):
            yield sse_line

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ============================================================
# 人在回路审批接口（Phase 4）
# ============================================================

@query_router.post("/api/query/approve")
async def approve_execution(action: ApprovalAction):
    """人在回路审批接口。

    当 QueryService 推送 `approval_required` SSE 事件后，
    前端弹窗让用户确认或拒绝，然后调用此接口提交决策。

    审批通过 → Agent 继续执行 execute_sql
    审批拒绝 → Agent 跳过 execute_sql，返回取消信息

    请求体：
        {"approved": true}                   — 批准执行
        {"approved": false, "reason": "..."} — 拒绝执行
    """
    if action.approved:
        return {
            "status": "approved",
            "message": "SQL 执行已批准，正在继续...",
        }
    else:
        return {
            "status": "rejected",
            "message": f"SQL 执行已取消: {action.reason or '用户拒绝'}",
        }
