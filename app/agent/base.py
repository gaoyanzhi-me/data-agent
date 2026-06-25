"""查询流程节点基类

定义统一的节点接口规范，提供通用功能。
"""
import time
from abc import ABC, abstractmethod
from typing import TypeVar

from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.exceptions import ProcessError
from app.core.log import logger

T = TypeVar("T")  # 泛型状态类型


class QueryBaseNode(ABC):
    """查询流程节点基类。

    所有节点类都应继承此基类，实现 process 方法。
    基类提供统一的日志、任务追踪和错误处理。

    Attributes:
        name: 节点名称，子类应覆盖。
        config: 配置对象。
        logger: 日志记录器。
    """

    name: str = "base_node"

    def __init__(self):
        pass

    async def __call__(self, state: T, runtime: Runtime[DataAgentContext]) -> T:
        """节点执行入口（异步）。

        LangGraph 调用节点时会调用此方法。
        提供统一的日志输出、任务追踪和异常处理。

        Args:
            state: 图状态字典。
            runtime: LangGraph 运行时上下文。

        Returns:
            更新后的状态字典。

        Raises:
            QueryProcessError: 节点执行失败时抛出。
        """
        try:
            logger.info(f"--- {self.name} 开始 ---")
            # 2. 执行节点
            start_time = time.time()

            result = await self.process(state, runtime)

            # 3. 执行节点成功
            end_time = time.time()
            logger.info(f"--- {self.name} 完成 ---耗时：{end_time - start_time}s ---")

            return result
        except Exception as e:
            logger.error(f"{self.name} 执行失败: {e}")
            raise ProcessError(
                message=str(e),
                node_name=self.name,
                cause=e
            )

    @abstractmethod
    async def process(self, state: T, runtime: Runtime[DataAgentContext]) -> T:
        """节点核心处理逻辑（异步）。

        子类必须实现此方法。

        Args:
            state: 图状态字典。
            runtime: LangGraph 运行时上下文。

        Returns:
            更新后的状态字典。
        """
        pass

    def log_step(self, step_name: str, message: str = ""):
        """记录步骤日志。

        Args:
            step_name: 步骤名称。
            message: 附加信息。
        """
        log_msg = f"[{step_name}]"
        if message:
            log_msg += f" {message}"
        logger.info(log_msg)
