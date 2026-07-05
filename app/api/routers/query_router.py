"""Query API Router — 自然语言转 SQL 查询接口。

使用 Deep Agents 构建的 Agent 处理用户查询，
以 SSE 流式返回执行进度和最终结果。

SSE 输出格式：
- data: {"stage": "提取业务关键词"}       — 执行阶段进度
- data: {"message": "LLM token 流"}       — 推理文本（可选）
- data: {"approval_required": {...}}      — 人在回路审批请求
- data: {"result": {"session_id":"...","task_id":"...","result_json":[...],"page_info":{...}}}  — 统一结果
- data: {"error": "错误描述"}             — 异常

Phase 5 改造：
- 新增 GET /api/query/page 分页接口（含 sql_hash 校验 + 动态 row_count 更新）
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import uuid

from fastapi import APIRouter, HTTPException, Query as QueryParam
from pydantic import BaseModel, Field
from starlette.responses import StreamingResponse

from app.api.schemas.query_schema import QuerySchema
from app.api.schemas.result_schema import PageResult, Result
from app.clients.mysql_client_manager import mysql_client_manager_meta, mysql_client_manager_dw
from app.core.log import logger
from app.repositories.mysql.chat_mysql_repository import ChatMysqlRepository
from app.repositories.mysql.dw_mysql_repository import DwMySQLRepository
from app.services.query_service import get_query_service
from skills.nl2sql.scripts.sql_rules import check_non_select_statement

query_router = APIRouter(
    prefix="/api/talk",
    tags=["对话信息"]
)

# 单例式 service 实例（启动后由 lifespan 初始化，或首次使用时懒加载）
_query_service = get_query_service()


# ============================================================
# 人在回路审批请求体
# ============================================================

class ApprovalAction(BaseModel):
    """审批操作请求体。

    前端收到 approval_required SSE 事件后，
    弹窗让用户确认/拒绝，然后调用此接口提交决策。

    字段：
        approval_id: 审批请求唯一标识（来自 SSE approval_required.approval_id）
        approved: 是否批准执行：true=批准，false=拒绝
        reason: 拒绝原因（approved=false 时填写）
    """
    approval_id: str = Field(..., description="审批请求唯一标识")
    approved: bool = Field(..., description="是否批准执行：true=批准，false=拒绝")
    reason: str = Field(default="", description="拒绝原因（approved=false 时填写）")


@query_router.post("/query")
async def query(body: QuerySchema):
    """自然语言查询接口。

    接收用户自然语言问题，通过 Deep Agent 处理并返回 SSE 流式结果。

    返回格式（SSE text/event-stream）：
    - data: {"stage": "..."}       — 进度阶段
    - data: {"message": "..."}     — LLM 推理 token
    - data: {"result": {...}}      — 统一查询结果
    - data: {"error": "..."}       — 异常信息
    """
    user_session_id = body.session_id

    # 预生成 session_id + 提前入库（新会话必须等 SSE 流下发前就存在于 DB，
    #   否则前端收到 result 后调用 fetchSessions() 会因竞态拿不到这条记录）
    if not user_session_id:
        user_session_id = f"sess_{uuid.uuid4().hex[:12]}"
        async with mysql_client_manager_meta.session_factory() as meta_session:
            async with meta_session.begin():
                chat_repo = ChatMysqlRepository(meta_session)
                await chat_repo.save_empty_session(user_session_id, body.query)

    # 入口处检查对话数量限制
    if user_session_id:
        async with mysql_client_manager_meta.session_factory() as meta_session:
            chat_repo = ChatMysqlRepository(meta_session)
            count = await chat_repo.count_by_session(user_session_id)
        if count >= 20:
            raise HTTPException(
                status_code=429,
                detail="当前会话对话数量已达上限（10组对话），请新建会话继续",
            )

    async def generate():
        """SSE 生成器：缓存命中直接执行 / 未命中走 Agent + 流结束后保存对话。"""
        query_service = get_query_service()
        executed_sql = ""
        row_count = 0
        actual_session_id = user_session_id
        error_msg = None
        task_id = None

        # ── L1: 精确查询缓存（查 MySQL chat_message 表）────────
        async with mysql_client_manager_meta.session_factory() as meta_session:
            from app.repositories.mysql.chat_mysql_repository import ChatMysqlRepository
            chat_repo = ChatMysqlRepository(meta_session)
            cached_sql = await chat_repo.get_cached_sql(body.query)

        if cached_sql is not None:
            task_id = f"task_{uuid.uuid4().hex[:12]}"
            try:
                if mysql_client_manager_dw.session_factory is None:
                    mysql_client_manager_dw.init()
                async with mysql_client_manager_dw.session_factory() as dw_session:
                    dw_repo = DwMySQLRepository(dw_session)
                    # EXPLAIN 校验：表结构可能已变更，历史 SQL 可能不兼容
                    await dw_repo.validate_sql(cached_sql)
                    # 分页模式：LIMIT 20 + 总行数（与 execute_sql_tool 保持一致）
                    limited_sql = f"SELECT * FROM ({cached_sql}) AS _lt LIMIT 20"
                    data = await dw_repo.execute_sql(limited_sql)
                    count_sql = f"SELECT COUNT(*) AS total FROM ({cached_sql}) AS _cnt"
                    total = (await dw_repo.execute_sql(count_sql))[0]["total"]

                executed_sql = cached_sql
                row_count = total

                from app.deep_agent.tools.execute_sql import _normalize_rows
                data = _normalize_rows(data)

                yield (f"data: {json.dumps({'stage': f'命中缓存，直接执行 \u2713，返回 {total} 行'})}\n\n")
                yield ("data: " + json.dumps({
                    "result": {
                        "session_id": actual_session_id,
                        "task_id": task_id,
                        "result_json": data,
                        "page_info": {
                            "total": total,
                            "page": 1,
                            "page_size": 20,
                            "has_more": total > 20,
                        },
                    }
                }) + "\n\n")
            except Exception:
                logger.warning("缓存 SQL 校验/执行失败，回退到 Agent 流程")
                cached_sql = None  # 标记回退
                executed_sql = ""
                row_count = 0

        if cached_sql is None:
            # ── 缓存未命中：走 Agent 流程 ──────────────────────────
            try:
                async for sse_line in query_service.query(
                        body.query,
                        session_id=user_session_id,
                ):
                    yield sse_line
            finally:
                task_id = query_service.task_id
                executed_sql = query_service.executed_sql
                row_count = query_service.executed_row_count
                actual_session_id = query_service.session_id
                if query_service.was_rejected:
                    executed_sql = query_service.rejected_sql
                    row_count = 0
                    error_msg = query_service.reject_reason or "用户拒绝执行，sql已保存"
                elif query_service.was_cancelled:
                    error_msg = "异常断开，已取消执行"

        # ── 保存对话 + 长期记忆（缓存命中 / Agent 流程共用）─────────
        if not executed_sql and not error_msg:
            error_msg = "SQL 未生成"

        async def _save_conversation():
            if not task_id:
                return
            sql_hash = (
                hashlib.sha256(executed_sql.encode()).hexdigest()
                if executed_sql else None
            )
            async with mysql_client_manager_meta.session_factory() as meta_session:
                async with meta_session.begin():
                    chat_repo = ChatMysqlRepository(meta_session)
                    await chat_repo.save_conversation(
                        session_id=actual_session_id,
                        task_id=task_id,
                        user_query=body.query,
                        sql_text=executed_sql if executed_sql else None,
                        sql_hash=sql_hash,
                        error=error_msg,
                        row_count=row_count if executed_sql else None,
                    )

        try:
            await asyncio.shield(_save_conversation())
            # 写入 MinIO 长期记忆（条件写入）
            # - L1 缓存命中（cached_sql 非空）→ 跳过（Section 3.5）
            # - L2 历史参考命中 → 跳过（Section 4.3）
            # - 全新查询（无 L1/L2）→ 写入
            should_write_memory = (
                    task_id
                    and executed_sql
                    and not error_msg
                    and cached_sql is None  # 跳过 L1 缓存命中
                    and not query_service.used_l2_reference  # 跳过 L2 参考命中
            )
            if should_write_memory:
                from app.deep_agent.agent import append_memory_entry
                append_memory_entry(
                    user_query=body.query,
                    task_id=task_id,
                )
            elif query_service.used_l2_reference:
                logger.info("L2 参考命中，跳过 MinIO 记忆写入")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("save_conversation failed: {}", e)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # 禁用 Nginx 缓冲
        },
    )


@query_router.post("/query/stream")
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
# 分页接口
# ============================================================

@query_router.get("/query/page")
async def get_page(
        task_id: str = QueryParam(..., description="查询任务 ID"),
        page: int = QueryParam(1, ge=1, description="页码，从 1 开始"),
        page_size: int = QueryParam(20, ge=1, le=100, description="每页行数，默认 20，最大 100"),
):
    """分页翻页接口。

    根据 task_id 从缓存中取出 SQL，构造 LIMIT/OFFSET 查询返回指定页数据。
    每次请求重新 COUNT(*) 以保证数据一致性，row_count 变化时自动更新。

    参数：
        task_id: 查询任务 ID（来自 SSE result.task_id）
        page: 页码（从 1 开始）
        page_size: 每页行数（1-100，默认 20）

    返回：
        {"data": [...], "page": 2, "page_size": 20, "total": 159}
    """
    # 1. 从 chat_message 取 SQL + row_count
    async with mysql_client_manager_meta.session_factory() as meta_session:
        chat_repo = ChatMysqlRepository(meta_session)
        msg = await chat_repo.get_by_task_id(task_id)

    if not msg or not msg.sql_text:
        return Result(code=500, status="error", message="task_id 不存在或 SQL 为空", data=None).model_dump()

    # 1.1 如果该任务保存时携带 error（如"用户拒绝执行"），禁止翻页查询
    if msg.error and msg.error.strip():
        return Result(
            code=500, status="error",
            message=msg.error, data=None,
        ).model_dump()

    # 2. 校验 sql_hash 防篡改
    sql = msg.sql_text
    computed_hash = hashlib.sha256(sql.encode()).hexdigest()
    if computed_hash != msg.sql_hash:
        logger.warning("task_id={} sql_hash 校验失败", task_id)
        return Result(code=500, status="error", message="SQL 校验失败，可能被篡改", data=None).model_dump()

    # 3. 安全检查
    violation = check_non_select_statement(sql)
    if violation:
        return Result(code=500, status="error", message=f"SQL 安全校验失败：{violation.message}", data=None).model_dump()

    # 4. 重新执行 COUNT(*) 获取最新 total
    if mysql_client_manager_dw.session_factory is None:
        mysql_client_manager_dw.init()

    async with mysql_client_manager_dw.session_factory() as dw_session:
        dw_repo = DwMySQLRepository(dw_session)

        count_sql = f"SELECT COUNT(*) AS total FROM ({sql}) AS _cnt"
        count_result = await dw_repo.execute_sql(count_sql)
        fresh_total = count_result[0]["total"]

        # 5. 如果 total 发生变化，更新 chat_message.row_count
        if fresh_total != msg.row_count:
            async with mysql_client_manager_meta.session_factory() as meta_session:
                async with meta_session.begin():
                    update_repo = ChatMysqlRepository(meta_session)
                    await update_repo.update_row_count(task_id, fresh_total)
            logger.info("task_id={} row_count 更新: {} → {}", task_id, msg.row_count, fresh_total)

        # 6. 超出范围返回空
        if (page - 1) * page_size >= fresh_total:
            return Result(
                code=200,
                status="success",
                message="",
                data=PageResult(
                    total=fresh_total,
                    page=page,
                    page_size=page_size,
                    total_pages=math.ceil(fresh_total / page_size) if fresh_total > 0 else 1,
                    items=[],
                ).model_dump(),
            ).model_dump()

        # 7. 构造分页 SQL + 执行
        offset = (page - 1) * page_size
        page_sql = f"SELECT * FROM ({sql}) AS _p LIMIT {page_size} OFFSET {offset}"
        data = await dw_repo.execute_sql(page_sql)

    return Result(
        code=200,
        status="success",
        message="",
        data=PageResult(
            total=fresh_total,
            page=page,
            page_size=page_size,
            total_pages=math.ceil(fresh_total / page_size) if fresh_total > 0 else 1,
            items=data,
        ).model_dump(),
    ).model_dump()


# ============================================================
# 人在回路审批接口
# ============================================================

@query_router.post("/query/approve")
async def approve_execution(action: ApprovalAction):
    """人在回路审批接口。

    当 QueryService 推送 `approval_required` SSE 事件后，
    前端弹窗让用户确认或拒绝，然后调用此接口提交决策。

    审批通过 → Agent 继续执行 execute_sql
    审批拒绝 → Agent 跳过 execute_sql，返回取消信息

    请求体：
        {"approval_id": "approve_a1b2c3d4", "approved": true}               — 批准执行
        {"approval_id": "approve_a1b2c3d4", "approved": false, "reason": "..."} — 拒绝执行
    """
    from app.services.query_service import set_hitl_decision

    success = set_hitl_decision(
        approval_id=action.approval_id,
        approved=action.approved,
        reason=action.reason,
    )

    if not success:
        raise HTTPException(
            status_code=404,
            detail=f"审批请求 {action.approval_id} 不存在或已过期",
        )

    if action.approved:
        return Result(
            code=200,
            status="success",
            message="SQL 执行已批准，正在继续...",
            data={"action": "approved", "approval_id": action.approval_id},
        ).model_dump()
    else:
        return Result(
            code=200,
            status="success",
            message=f"SQL 执行已取消: {action.reason or '用户拒绝'}",
            data={"action": "rejected", "approval_id": action.approval_id},
        ).model_dump()
