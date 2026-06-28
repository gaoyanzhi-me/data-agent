"""Query API Router - 接入 Deep Agent 的查询接口。

使用 deepagents 创建的 Agent 处理自然语言查询，
支持 SSE 流式返回执行进度和最终结果。
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends
from starlette.responses import StreamingResponse

from app.api.schemas.query_schema import QuerySchema
from app.deep_agent.agent import create_nl2sql_agent

logger = logging.getLogger(__name__)

query_router = APIRouter()


async def get_agent():
    """依赖注入：创建并缓存 Deep Agent 实例。

    每次请求创建新实例（长期记忆未启用，无状态需求）。
    未来启用记忆后可改为单例 + checkpointer。
    """
    return create_nl2sql_agent()


@query_router.post("/api/query")
async def query(body: QuerySchema, agent=Depends(get_agent)):
    """自然语言查询接口。

    接收用户自然语言问题，通过 Deep Agent 处理并返回 SSE 流式结果。

    返回格式（SSE text/event-stream）：
    - event: thinking, data: {...}  — Agent 推理进度
    - event: tool_call, data: {...} — Tool/Sub-Agent 调用
    - event: result, data: {...}   — 最终结果（SQL + 数据）
    """

    async def generate():
        """SSE 事件生成器。"""
        try:
            # 使用 astream_events 获取流式事件
            # deepagents 基于 LangGraph，支持 astream_events API
            async for event in agent.astream_events(
                input={"messages": [{"role": "user", "content": body.query}]},
                version="v2",
            ):
                event_type = event.get("event", "")
                data = event.get("data", {})

                # 过滤感兴趣的事件类型，转发为 SSE
                if event_type in ("on_chat_model_stream",):
                    # LLM token 流
                    chunk = data.get("chunk", {})
                    content = getattr(chunk, "content", "")
                    if content:
                        yield f"event: token\ndata: {json.dumps({'content': content}, ensure_ascii=False)}\n\n"

                elif event_type in ("on_tool_start",):
                    tool_name = event.get("name", "")
                    yield f"event: tool_start\ndata: {json.dumps({'tool': tool_name}, ensure_ascii=False)}\n\n"

                elif event_type in ("on_tool_end",):
                    tool_name = event.get("name", "")
                    output = data.get("output", "")
                    yield f"event: tool_end\ndata: {json.dumps({'tool': tool_name, 'output': str(output)[:500]}, ensure_ascii=False)}\n\n"

            # 流结束，发送 final result
            yield f"event: done\ndata: {json.dumps({'status': 'completed'}, ensure_ascii=False)}\n\n"

        except Exception as e:
            logger.exception("Query failed")
            yield f"event: error\ndata: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # 禁用 Nginx 缓冲
        },
    )
