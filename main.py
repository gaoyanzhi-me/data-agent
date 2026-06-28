# 导入FastAPI核心类
import uuid

import uvicorn
from fastapi import FastAPI, Request

from app.api.routers.query_router import query_router
from app.core.context import set_request_id
from app.core.lifespan import lifespan

# 创建FastAPI应用实例
app = FastAPI(
    lifespan=lifespan,
    title="Data Agent API",
    description="NL2SQL Deep Agent - 自然语言转 SQL 智能体系统",
    version="2.0.0",
)

# 注册路由
app.include_router(query_router)


# 请求ID中间件
@app.middleware("http")
async def add_request_cxt_var(request: Request, call_next):
    set_request_id(uuid.uuid4())
    return await call_next(request)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=False)
