"""Query Service — NL2SQL 查询服务层（Deep Agents 版）。

将 Deep Agent 的创建、调用和 SSE 流式输出封装在服务层，
与 API 路由解耦。遵循设计文档 `deepagents_transformation.md` §8.5 的格式约定。

SSE 输出格式（data-only，通过 JSON key 区分事件类型）：
- data: {"stage": "检索字段信息"}         — 进度阶段
- data: {"message": "token内容"}          — LLM token 流
- data: {"result": "查询结果"}            — 最终结果
- data: {"error": "错误信息"}             — 异常
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncGenerator, Optional

from app.deep_agent.agent import create_nl2sql_agent
from app.deep_agent.config import DeepAgentConfig

logger = logging.getLogger(__name__)

# ============================================================
# Tool 名称 → 中文 stage 描述 映射表
# ============================================================

STAGE_MAP: dict[str, str] = {
    # 主 Agent Tools
    "extract_keywords": "提取业务关键词",
    "get_table_schema": "获取数据库表结构",
    "get_db_context": "获取数据库环境信息",
    "validate_sql": "校验 SQL 语法",
    "execute_sql": "执行 SQL 查询",
    # Sub-Agent
    # deepagents 内部调用 Sub-Agent 是通过 task 工具，事件名为 "task"
    # 但我们仍保留子智能体描述用于日志
    "column-recaller": "检索相关字段",
    "metric-recaller": "检索业务指标",
    "value-recaller": "检索字段取值",
}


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
        self._config = config

    async def query(
        self,
        user_query: str,
        disable_interrupt: bool = False,
    ) -> AsyncGenerator[str, None]:
        """执行自然语言查询，以 SSE 格式流式返回结果。

        使用 Deep Agent 的 astream_events API 获取类型化事件，
        映射为 `{stage, result, error, message}` 格式的 SSE 输出。

        参数：
            user_query: 用户自然语言查询
            disable_interrupt: 是否禁用人工审批（测试/调试用）

        Yields:
            SSE 格式字符串，例如:
                data: {"stage": "提取业务关键词"}\n\n
                data: {"result": "查询结果"}\n\n
                data: {"error": "错误信息"}\n\n
        """
        interrupt_on = {} if disable_interrupt else None

        try:
            agent = create_nl2sql_agent(
                config=self._config,
                interrupt_on=interrupt_on,
            )
        except Exception as e:
            logger.exception("Failed to create Deep Agent")
            yield _sse_data({"error": f"Agent 创建失败: {e}"})
            return

        try:
            async for event in agent.astream_events(
                input={"messages": [{"role": "user", "content": user_query}]},
                version="v2",
            ):
                sse_line = self._map_event(event)
                if sse_line:
                    yield sse_line

        except asyncio.CancelledError:
            logger.warning("Query cancelled by client")
            yield _sse_data({"error": "查询已取消"})
        except Exception as e:
            logger.exception("Query execution failed")
            yield _sse_data({"error": f"查询执行失败: {e}"})

    # -------- 事件映射 --------

    def _map_event(self, event: dict) -> Optional[str]:
        """将 LangGraph 事件映射为 SSE 行。

        参数：
            event: astream_events v2 格式的事件字典

        返回：
            SSE 行字符串，或 None（过滤掉不感兴趣的事件）
        """
        event_type = event.get("event", "")
        tool_name = event.get("name", "")
        data = event.get("data", {})

        # ================================================================
        # Tool 调用开始 → stage 进度
        # ================================================================
        if event_type == "on_tool_start":
            stage_desc = STAGE_MAP.get(tool_name, f"执行: {tool_name}")
            return _sse_data({"stage": stage_desc})

        # ================================================================
        # Tool 调用结束
        # ================================================================
        if event_type == "on_tool_end":
            output = data.get("output", "")

            # execute_sql 的结果 → 最终 result
            if tool_name == "execute_sql":
                return _sse_data({"result": str(output)[:2000]})

            # 其他 tool 完成 → stage 完成提示
            return None  # 不推送，减少 SSE 噪声

        # ================================================================
        # LLM token 流 → message
        # ================================================================
        if event_type == "on_chat_model_stream":
            chunk = data.get("chunk", {})
            content = getattr(chunk, "content", "")
            if content and isinstance(content, str) and content.strip():
                return _sse_data({"message": content})

        return None


# ============================================================
# 辅助函数
# ============================================================

def _sse_data(payload: dict) -> str:
    """将 dict 序列化为 SSE data 行。

    遵循设计文档格式：`data: {json}\n\n`
    不使用 event: 前缀，通过 payload 中的 key 区分事件类型。
    """
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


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


__all__ = ["QueryService", "get_query_service"]
