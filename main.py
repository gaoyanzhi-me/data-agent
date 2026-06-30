# loguru 全局配置必须在所有 app 子模块导入之前完成
# 否则子模块中的 logger.info() 会使用未配置的默认格式
import app.core.log  # noqa: F401 — 副作用导入，配置 loguru 全局 format/sink

import uuid
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.routers.chart_router import chart_router
from app.api.routers.history_router import history_router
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

# CORS 中间件 — 允许前端跨域访问
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],  # Vite 开发服务器
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册 API 路由
app.include_router(query_router)
app.include_router(chart_router)
app.include_router(history_router)

# 生产模式：托管前端静态文件
web_dist = Path(__file__).parent / "web" / "dist"
if web_dist.exists():
    app.mount("/", StaticFiles(directory=str(web_dist), html=True), name="static")


# 请求ID中间件
@app.middleware("http")
async def add_request_cxt_var(request: Request, call_next):
    set_request_id(uuid.uuid4())
    return await call_next(request)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=False)
