"""
创建上下文变量对象， 用于在异步/多请求场景下存储和获取当前请求的唯一标识request_id
参数1：上下文变量的名称，用于标识变量的用途
参数2：指定默认值，当未显式设置reqeust_id时，获取到的值为1
"""
import asyncio
from contextvars import ContextVar
from typing import Optional

_req_id_context_var: ContextVar[int] = ContextVar("request_id", default=1)


def set_request_id(request_id: int):
    _req_id_context_var.set(request_id)


def get_request_id() -> int:
    return _req_id_context_var.get()


# ---- 进度队列（工具内部向前端推送进度消息） ----

_progress_queue_var: ContextVar[Optional["asyncio.Queue"]] = ContextVar(
    "progress_queue", default=None,
)


def set_progress_queue(q: "asyncio.Queue") -> None:
    """设置当前请求的进度队列（由 QueryService 在每次 query 时调用）。"""
    _progress_queue_var.set(q)


def get_progress_queue() -> Optional["asyncio.Queue"]:
    """获取当前请求的进度队列。工具内部通过此函数获取队列来推送进度。"""
    return _progress_queue_var.get(None)


if __name__ == "__main__":
    # 测试同一个请求中操作
    async def test1():
        print("====在同一个请求中（也就是同一个循环任务中操作）===）")
        print(f"获取request_id={get_request_id()}")
        set_request_id(3)
        print(f"设置为3后获取reqeust_id={get_request_id()}")
        set_request_id(4)
        print(f"设置为4后获取reqeust_id={get_request_id()}")


    asyncio.run(test1())


    # 模拟请求1操作
    async def req1():
        print("执行请求1..。")
        print(f"获取request_id={get_request_id()}")
        set_request_id(5)
        print(f"设置为5后获取reqeust_id={get_request_id()}")


    # 模拟请求2操作
    async def req2():
        print("执行请求2..。")
        print(f"获取request_id={get_request_id()}")
        set_request_id(6)
        print(f"设置为6后获取reqeust_id={get_request_id()}")


    # 测试不同请求中操作
    async def test2():
        print("====在多个请求中（也就是多个循环任务中操作===")
        cor1 = req1()
        cor2 = req2()
        await asyncio.gather(cor1, cor2)


    asyncio.run(test2())
