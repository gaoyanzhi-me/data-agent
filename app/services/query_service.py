"""Query Service — NL2SQL 查询服务层（Deep Agents 版）。

将 Deep Agent 的创建、调用和 SSE 流式输出封装在服务层，
与 API 路由解耦。遵循设计文档 `deepagents_transformation.md` §8.5 的格式约定。

SSE 输出格式（5 种事件）：
- data: {"stage": "检索字段信息"}                      — 节点/任务开始
- data: {"stage": "检索字段信息 ✓，耗时 1.2s"}         — 节点完成（含耗时）
- data: {"stage": "任务完成：检索相关字段，耗时 2.1s"}  — Sub-Agent 任务完成
- data: {"approval_required": {"approval_id":..., "sql":..., "message":...}}  — 人在回路审批
- data: {"result": {"session_id":"...","task_id":"...","result_json":[...],"page_info":{...}}}  — 统一结果（Phase 3）
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import AsyncGenerator, Dict, Optional

from langgraph.types import Command

from app.core.context import set_progress_queue, get_request_id
from app.core.log import logger
from app.deep_agent.agent import create_nl2sql_agent, set_l2_user_query
from app.deep_agent.config import DeepAgentConfig
from app.deep_agent.tools.execute_sql import get_result_cache
from app.deep_agent.tools.get_table_schema import clear_table_schema_cache

# ============================================================
# Tool 名称 → 中文 stage 描述 映射表
# ============================================================

STAGE_MAP: dict[str, str] = {
    # 主 Agent Tools（函数名带 _tool 后缀）
    "extract_keywords_tool": "提取业务关键词",
    "get_table_schema_tool": "获取数据库表结构",
    "get_db_context_tool": "获取数据库环境信息",
    "execute_sql_tool": "执行 SQL 查询",
    # Sub-Agent 名称
    "column-recaller": "检索相关字段",
    "metric-recaller": "检索业务指标",
    "sql-generator": "生成 SQL 查询语句",
    # Sub-Agent 内部工具（也带 _tool 后缀）
    "search_columns_tool": "向量检索字段",
    "search_metrics_tool": "向量检索指标",
    "search_values_tool": "全文检索字段取值",
}

# deepagents 内置/中间件工具名称，不应泄露到前端 SSE
_INTERNAL_TOOL_NAMES = frozenset({
    # 文件系统工具（FileSystemMiddleware）
    "ls",
    "glob",
    "grep",
    "read_file",
    "write_file",
    "edit_file",
    # TODO 清单工具（TodoListMiddleware）
    "write_todos",
})

# deepagents 内部节点名称，不应出现在日志里
_INTERNAL_CHAIN_NAMES = frozenset({
    "LangGraph",
    "RunnableSequence",
    "tools",
    "model",
    "SummarizationMiddleware.before_model",
    "SummarizationMiddleware.after_model",
    "TodoListMiddleware.before_agent",
    "TodoListMiddleware.after_agent",
    "TodoListMiddleware.before_model",
    "TodoListMiddleware.after_model",
    "SkillsMiddleware.before_agent",
    "SkillsMiddleware.after_agent",
    "SkillsMiddleware.before_model",
    "SkillsMiddleware.after_model",
    "MemoryMiddleware.before_agent",
    "MemoryMiddleware.after_agent",
    "PatchToolCallsMiddleware.before_agent",
    "PatchToolCallsMiddleware.after_agent",
    "HumanInTheLoopMiddleware.before_agent",
    "HumanInTheLoopMiddleware.after_agent",
    "HumanInTheLoopMiddleware.before_model",
    "HumanInTheLoopMiddleware.after_model",
})

# ============================================================
# 人在回路审批 — query_service ↔ query_router 通信桥梁
# ============================================================

_pending_hitl: dict[str, dict] = {}


def set_hitl_decision(approval_id: str, approved: bool, reason: str = "") -> bool:
    """设置人在回路审批决策（由 /query/approve 端点调用）。

    参数：
        approval_id: 审批请求唯一标识
        approved: True=批准执行, False=拒绝
        reason: 拒绝原因（approved=False 时填写）

    返回：
        True 表示成功找到并设置了决策，False 表示 approval_id 无效
    """
    entry = _pending_hitl.get(approval_id)
    if entry is None:
        return False
    entry["approved"] = approved
    entry["reason"] = reason
    entry["event"].set()
    logger.info(f"[HITL] 审批决策已设置: approval_id={approval_id}, approved={approved}")
    return True


class QueryService:
    """NL2SQL 查询服务。

    封装 Deep Agent 的创建与调用，提供 SSE 格式的流式输出。
    遵循设计文档 §8.5 的 `{stage, result, error}` 格式。
    """

    def __init__(self, config: Optional[DeepAgentConfig] = None):
        """初始化查询服务。

        参数：
            config: DeepAgentConfig。为 None 时从 app_config 加载默认配置。
        """
        self._config = config or DeepAgentConfig.from_app_config()
        # key = (tool_name, run_id)，避免同名工具并发调用互相覆盖 start_time
        self._tool_start_times: Dict[tuple, float] = {}
        # 记录已打印过"开始"的工具名，同一工具多次调用只打印一次开始日志
        self._logged_tool_starts: set = set()
        # 缓存 task 工具调用时对应的实际 Sub-Agent 类型（run_id → subagent_type）
        self._task_subagent_types: Dict[str, str] = {}
        # execute_sql 是否已完成 — 标记后立即 break SSE 流，跳过 LLM 二次分析
        self._sql_executed: bool = False
        # Phase 3: 当前请求的 session_id 和 task_id（由 query() 入口设置）
        self._session_id: str = ""
        self._task_id: str = ""
        # Phase 3: execute_sql 执行后保存的 SQL 和行数（供 Phase 4 写入 chat_message）
        self._executed_sql: str = ""
        self._executed_row_count: int = 0
        # Phase 5: 用户在回路中拒绝执行时保存的 SQL（供 Phase 4 写入 chat_message）
        self._rejected_sql: str = ""
        self._was_rejected: bool = False
        self._reject_reason: str = ""
        self._was_cancelled: bool = False
        # sql-generator 调用次数计数器（首次生成 + 优化重试，最多 2 次）
        self._sql_generator_call_count: int = 0
        # L2 参考缓存追踪：是否在本次查询中使用了历史查询参考
        self._used_l2_reference: bool = False

    async def query(
        self,
        user_query: str,
        session_id: str = "",
        disable_interrupt: bool = False,
    ) -> AsyncGenerator[str, None]:
        """执行自然语言查询，以 SSE 格式流式返回结果。

        使用 Deep Agent 的 astream_events API 获取类型化事件，
        映射为 `{stage, result, error, message}` 格式的 SSE 输出。

        参数：
            user_query: 用户自然语言查询
            session_id: 会话ID（空字符串时自动生成 sess_xxx）
            disable_interrupt: 是否禁用人工审批（测试/调试用）

        Yields:
            SSE 格式字符串，例如:
                data: {"stage": "提取业务关键词"}\n\n
                data: {"result": {"session_id":"...","task_id":"...","result_json":[...],"page_info":{...}}}\n\n
                data: {"error": "错误信息"}\n\n
        """
        # Phase 3: 生成 session_id 和 task_id
        self._session_id = session_id or f"sess_{uuid.uuid4().hex[:12]}"
        self._task_id = f"task_{uuid.uuid4().hex[:12]}"

        # 每次查询重置工具调用跟踪状态
        self._tool_start_times.clear()
        self._logged_tool_starts.clear()
        self._task_subagent_types.clear()
        self._sql_executed = False
        self._executed_sql = ""
        self._executed_row_count = 0
        self._rejected_sql = ""
        self._was_rejected = False
        self._reject_reason = ""
        self._was_cancelled = False
        self._sql_generator_call_count = 0
        self._used_l2_reference = False
        # 清空表结构缓存，保证每次查询都会重新拉取一次，本次查询内重复调用则命中缓存
        clear_table_schema_cache()

        # 设置 L2 用户查询（供中间件使用）
        set_l2_user_query(user_query)

        try:
            interrupt_on = {} if disable_interrupt else None
            agent = create_nl2sql_agent(
                config=self._config,
                interrupt_on=interrupt_on,
            )
        except Exception as e:
            logger.exception("Failed to create Deep Agent")
            yield _sse_data({"error": f"Agent 创建失败: {e}"})
            return

        # 创建进度队列并注入 ContextVar（供工具内部推送进度消息）
        progress_queue: asyncio.Queue = asyncio.Queue()
        set_progress_queue(progress_queue)

        # 统一输出队列（agent 事件 + 工具进度消息 合并）
        output: asyncio.Queue = asyncio.Queue()

        # LangGraph thread_id — 用于中断检测和恢复
        thread_id = f"thread_{uuid.uuid4().hex[:12]}"
        agent_config = {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": self._config.recursion_limit,
        }

        # 初始输入（首次运行）或 Command（恢复运行）
        input_data = {"messages": [{"role": "user", "content": user_query}]}

        async def produce_agent_events():
            """运行 Agent，支持中断检测和人在回路恢复。

            使用 astream_events 流式输出事件。每次 astream_events 结束后，
            通过 agent.get_state() 检测是否存在 pending 中断：
            - 无中断 → 正常结束
            - 有中断（HumanInTheLoopMiddleware）→ 发射 approval_required，
              等待用户决策，以 Command(resume=...) 恢复执行
            """
            nonlocal input_data
            try:
                while True:
                    # 运行 Agent（首次调用传 messages，恢复调用传 Command）
                    stream_input = input_data if isinstance(input_data, dict) else input_data
                    async for event in agent.astream_events(
                        stream_input,
                        config=agent_config,
                        version="v2",
                    ):
                        try:
                            sse_line = self._map_event(event)
                        except Exception as map_err:
                            logger.exception("Single event mapping failed: {}", map_err)
                            await output.put(_sse_data({
                                "error": f"事件处理失败: {map_err}"
                            }))
                            continue
                        if sse_line:
                            await output.put(sse_line)
                        if self._sql_executed:
                            break  # SQL 已执行完成，不需要继续听 LLM 回复

                    # astream_events 结束 → 检查是否是中断
                    state = agent.get_state(agent_config)
                    if not (state.tasks and state.tasks[0].interrupts):
                        break  # 正常结束，无中断

                    # 提取 HITL 请求数据
                    interrupts = state.tasks[0].interrupts
                    hitl_request = interrupts[0].value
                    if not isinstance(hitl_request, dict):
                        break
                    action_requests = hitl_request.get("action_requests", [])
                    if not action_requests:
                        break

                    # 提取待执行的 SQL
                    sql = action_requests[0].get("args", {}).get("sql", "")
                    approval_id = f"hitl_{uuid.uuid4().hex[:8]}"

                    # 创建审批等待事件
                    event_obj = asyncio.Event()
                    _pending_hitl[approval_id] = {
                        "event": event_obj,
                        "approved": False,
                        "reason": "",
                    }

                    # 发射 approval_required SSE 事件
                    logger.info(
                        "[HITL] 中断触发: approval_id={}, sql={}",
                        approval_id, _truncate(sql, 200),
                    )
                    await output.put(_sse_data({
                        "approval_required": {
                            "approval_id": approval_id,
                            "sql": sql,
                            "message": "即将执行以下 SQL 查询，请确认是否继续",
                        }
                    }))

                    # 等待用户决策（35s 超时，比前端 30s 多 5s 缓冲）
                    try:
                        await asyncio.wait_for(event_obj.wait(), timeout=35)
                    except asyncio.TimeoutError:
                        logger.warning("[HITL] 审批超时: approval_id={}", approval_id)
                        _pending_hitl.pop(approval_id, None)
                    decision = _pending_hitl.pop(approval_id, {"approved": False, "reason": "异常断开，已取消执行"})

                    if decision.get("approved"):
                        logger.info("[HITL] 用户批准: approval_id={}", approval_id)
                        resume_value = {"decisions": [{"type": "approve"}]}
                    else:
                        reason = decision.get("reason", "用户拒绝")
                        logger.info("[HITL] 用户拒绝: approval_id={}, reason={}", approval_id, reason)
                        resume_value = {
                            "decisions": [{"type": "reject", "message": reason}]
                        }
                        # 保存被拒绝的 SQL 和原因，供 chat_message 持久化（query_router 读取）
                        self._rejected_sql = sql
                        self._was_rejected = True
                        self._reject_reason = reason

                    # 设置恢复输入 — 下次循环用 Command 恢复
                    input_data = Command(resume=resume_value)
                    # 重置 sql_executed 标志，因为恢复后可能再次触发
                    self._sql_executed = False

            except asyncio.CancelledError:
                logger.warning("Agent event producer cancelled")
            except Exception as e:
                logger.exception("Agent event producer failed")
                try:
                    await output.put(_sse_data({"error": f"Agent 执行失败: {e}"}))
                except Exception:
                    pass
            finally:
                # 先解除进度消费者的阻塞，再发结束信号
                progress_queue.put_nowait(None)
                await output.put(None)  # 唯一定时器 Sentinel

        async def produce_progress():
            """消费进度队列，将工具内部进度推入统一队列。"""
            try:
                while True:
                    msg = await progress_queue.get()
                    if msg is None:
                        break
                    await output.put(_sse_data({"stage": msg}))
            except asyncio.CancelledError:
                pass

        agent_task = asyncio.create_task(produce_agent_events())
        progress_task = asyncio.create_task(produce_progress())

        try:
            while True:
                item = await output.get()
                if item is None:
                    break
                yield item
        except asyncio.CancelledError:
            logger.warning("Query cancelled by client (SSE connection closed)")
            self._was_cancelled = True
            # 不 yield：客户端已断开，yield 会再次触发 CancelledError
            # 直接进入 finally 等待后台任务完成，保证 rejected_sql/was_rejected 被正确设置
        except Exception as e:
            logger.exception("Query execution failed")
            yield _sse_data({"error": f"查询执行失败: {e}"})
        finally:
            # 兜底：确保进度队列消费者退出
            try:
                progress_queue.put_nowait(None)
            except asyncio.QueueFull:
                pass
            await asyncio.gather(agent_task, progress_task, return_exceptions=True)

    @property
    def session_id(self) -> str:
        """获取当前请求的 session_id（供 Phase 4 对话保存使用）。"""
        return self._session_id

    @property
    def task_id(self) -> str:
        """获取当前请求的 task_id（供 Phase 4 对话保存使用）。"""
        return self._task_id

    @property
    def executed_sql(self) -> str:
        """获取 execute_sql 执行的 SQL 语句（供 Phase 4 对话保存使用）。"""
        return self._executed_sql

    @property
    def executed_row_count(self) -> int:
        """获取 execute_sql 执行结果的总行数（供 Phase 4 对话保存使用）。"""
        return self._executed_row_count

    @property
    def rejected_sql(self) -> str:
        """获取被用户拒绝的 SQL 语句（供 Phase 4 对话保存使用）。"""
        return self._rejected_sql

    @property
    def was_rejected(self) -> bool:
        """本次查询中用户是否拒绝了 SQL 执行。"""
        return self._was_rejected

    @property
    def reject_reason(self) -> str:
        """用户拒绝的原因（如：用户取消、用户确认超时，已取消执行）。"""
        return self._reject_reason

    @property
    def was_cancelled(self) -> bool:
        """本次查询中客户端是否异常断开（SSE 连接中止）。"""
        return self._was_cancelled

    @property
    def used_l2_reference(self) -> bool:
        """本次查询中是否使用了 L2 历史查询参考（命中后跳过 MinIO 写入）。"""
        return self._used_l2_reference

    # -------- 事件映射 --------

    def _map_event(self, event: dict) -> Optional[str]:
        """将 LangGraph 事件映射为 SSE 行，同步输出结构化控制台日志。

        对前端仅输出三种 SSE 事件：
        - on_tool_start → {"stage": "提取业务关键词"}
        - on_tool_end   → {"stage": "提取业务关键词 ✓"}
        - on_tool_end (execute_sql) → {"result": "..."}

        控制台日志格式对齐 app.log 已有风格：
        --- 提取业务关键词 (extract_keywords) 开始 ---
        --- 提取业务关键词 (extract_keywords) 完成 --- 耗时: 1.33s ---
        """
        event_type = event.get("event", "")
        tool_name = event.get("name", "")
        run_id = event.get("run_id", "")
        data = event.get("data", {})

        # ---- LLM 开始思考（空窗期提示）----
        if event_type == "on_chat_model_start":
            # 主 Agent 正在决策——当前没有活跃的工具调用（_tool_start_times 为空）
            # 且 SQL 尚未执行，说明用户在等 Agent 分析结果。推送提示避免前端空白。
            if not self._sql_executed and not self._tool_start_times:
                return _sse_data({"stage": "AI 正在分析中，请稍候..."})
            return None

        # ---- Tool 开始 ----
        if event_type == "on_tool_start":
            # 过滤 deepagents 内部工具（ls/glob/grep 等），不向前端推送
            if tool_name in _INTERNAL_TOOL_NAMES:
                return None
            # 特殊处理：task 工具（Sub-Agent 调度），提取实际子 Agent 名称
            if tool_name == "task":
                subagent_type = _extract_subagent_type(data)
                self._task_subagent_types[run_id] = subagent_type
                # sql-generator 特殊处理：L2 缓存 + 优化重试
                if subagent_type == "sql-generator":
                    self._sql_generator_call_count += 1
                    task_input = data.get("input", {})
                    task_desc = (task_input.get("description") or task_input.get("task", "")) if isinstance(task_input, dict) else ""
                    # 第二次调用 → 优化重试
                    if self._sql_generator_call_count == 2:
                        display_name = "正在优化 SQL 查询语句..."
                        logger.info("--- {} --- 开始 ---", display_name)
                        self._tool_start_times[(tool_name, run_id)] = time.time()
                        return _sse_data({"stage": display_name})
                    # 首次调用带参考标记 → L2 缓存命中（LLM 或中间件注入）
                    if "【历史参考】" in task_desc or "【历史参考 -" in task_desc:
                        self._used_l2_reference = True
                        logger.info("L2 参考命中: 匹配到历史查询参考示例")
                        display_name = "基于历史案例辅助生成 SQL"
                        self._tool_start_times[(tool_name, run_id)] = time.time()
                        return _sse_data({"stage": display_name})
                stage_desc = STAGE_MAP.get(subagent_type, subagent_type)
                display_name = f"执行任务：{stage_desc}"
                # task 工具每次调用都是不同的 Sub-Agent，每次都打印"开始"
                logger.info("--- {} --- 开始 ---", display_name)
            else:
                stage_desc = STAGE_MAP.get(tool_name, tool_name)
                display_name = stage_desc
                # 同一工具只打印一次"开始"日志（避免并行调用刷屏）
                if tool_name not in self._logged_tool_starts:
                    self._logged_tool_starts.add(tool_name)
                    logger.info("--- {} ({}) 开始 ---", stage_desc, tool_name)

            # 用 (tool_name, run_id) 精确记录每次调用的开始时间
            self._tool_start_times[(tool_name, run_id)] = time.time()
            return _sse_data({"stage": display_name})

        # ---- Tool 完成 ----
        if event_type == "on_tool_end":
            # 过滤 deepagents 内部工具（ls/glob/grep 等），不向前端推送
            if tool_name in _INTERNAL_TOOL_NAMES:
                return None
            start_time = self._tool_start_times.pop((tool_name, run_id), None)
            elapsed = f"{time.time() - start_time:.1f}s" if start_time else "?"

            # 特殊处理：task 工具 → 从缓存读取实际 Sub-Agent 名称
            if tool_name == "task":
                subagent_type = self._task_subagent_types.pop(run_id, "task")
                stage_desc = STAGE_MAP.get(subagent_type, subagent_type)
                # sql-generator 第二次调用（优化重试）→ 用优化完成文案
                if subagent_type == "sql-generator" and self._sql_generator_call_count == 2:
                    display_name = f"SQL 优化完成 ✓，耗时 {elapsed}"
                else:
                    # 避免在 HITL 流程中让用户误以为"整体任务已完成"
                    display_name = f"{stage_desc} ✓，耗时 {elapsed}"
                logger.info("--- {} ---", display_name)
            else:
                stage_desc = STAGE_MAP.get(tool_name, tool_name)
                display_name = f"{stage_desc} ✓，耗时 {elapsed}"
                self._logged_tool_starts.discard(tool_name)
                logger.info("--- {} ({}) 完成 --- 耗时: {} ---", stage_desc, tool_name, elapsed)

            output = data.get("output", "")

            # execute_sql → 从进程缓存读取数据，emit 统一 result 格式
            if tool_name == "execute_sql_tool":
                self._sql_executed = True
                cached = get_result_cache(get_request_id())
                logger.info(
                    "--- {} 完成 --- 耗时: {} ---",
                    stage_desc, elapsed,
                )
                if cached:
                    total = cached["total"]
                    lines = (
                        _sse_data({"stage": f"查询执行 ✓，返回 {total} 行"})
                        + _sse_data({"result": {
                            "session_id": self._session_id,
                            "task_id": self._task_id,
                            "result_json": cached["data"],
                            "page_info": {
                                "total": total,
                                "page": 1,
                                "page_size": 20,
                                "has_more": total > 20,
                            },
                        }})
                    )
                    # 保存 SQL 信息供后续写入 chat_message（Phase 4）
                    self._executed_sql = cached["sql"]
                    self._executed_row_count = total
                    return lines
                else:
                    return _sse_data({"stage": display_name})

            return _sse_data({"stage": display_name})

        # ---- LLM Token 流式推送（仅主 Agent 最终回复，过滤 Sub-Agent 内部推理）----
        if event_type == "on_chat_model_stream":
            if not self._sql_executed:
                return None
            chunk = data.get("chunk")
            if chunk and hasattr(chunk, "content") and chunk.content:
                content = chunk.content
                if isinstance(content, str) and content.strip():
                    return _sse_data({"message": content})
            return None

        # ---- Chain 级别事件（Sub-Agent 调度）----
        # 只打印用户定义的 Sub-Agent，过滤 deepagents 内部中间件节点
        if event_type == "on_chain_start":
            chain_name = event.get("name", "")
            if chain_name and chain_name not in _INTERNAL_CHAIN_NAMES:
                logger.info("--- Sub-Agent {} 开始 ---", chain_name)

        if event_type == "on_chain_end":
            chain_name = event.get("name", "")
            if chain_name and chain_name not in _INTERNAL_CHAIN_NAMES:
                logger.info("--- Sub-Agent {} 完成 ---", chain_name)

        # ---- 错误事件 ----
        if event_type == "on_tool_error":
            error_msg = data.get("error", "未知错误")
            logger.error("--- {} ({}) 执行失败: {} ---", STAGE_MAP.get(tool_name, tool_name), tool_name, str(error_msg)[:300])

        if event_type == "on_chain_error":
            chain_name = event.get("name", "")
            if chain_name not in _INTERNAL_CHAIN_NAMES:
                error_msg = data.get("error", "未知错误")
                logger.error("--- Sub-Agent {} 执行失败: {} ---", chain_name or "unknown", str(error_msg)[:300])

        return None


# ============================================================
# 辅助函数
# ============================================================

def _sse_data(payload: dict) -> str:
    """将 dict 序列化为 SSE data 行。"""
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _truncate(s: str, max_len: int) -> str:
    """截断字符串，超过长度末尾加 …"""
    if len(s) <= max_len:
        return s
    return s[:max_len] + "…"


def _extract_subagent_type(data: dict) -> str:
    """从 task 工具的 on_tool_start 事件 data 中提取 subagent_type。
    
    deepagents 的 SubAgentMiddleware 会将子 Agent 封装为名为 "task" 的 StructuredTool，
    输入 schema 为 TaskToolSchema(subagent_type, description)。
    通过 data["input"]["subagent_type"] 获取实际调用的子 Agent 名称。
    """
    tool_input = data.get("input", {})
    if isinstance(tool_input, dict):
        return tool_input.get("subagent_type", "task")
    return "task"


# ============================================================
# 服务单例（FastAPI 依赖注入用）
# ============================================================

_query_service: Optional[QueryService] = None


def get_query_service(config: Optional[DeepAgentConfig] = None) -> QueryService:
    """获取 QueryService 单例。

    参数：
        config: DeepAgentConfig。仅在首次创建时生效。
    """
    global _query_service
    if _query_service is None:
        _query_service = QueryService(config=config)
    return _query_service


__all__ = ["QueryService", "get_query_service", "set_hitl_decision"]
