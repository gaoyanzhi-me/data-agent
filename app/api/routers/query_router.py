
from fastapi import APIRouter
from fastapi.params import Depends
from starlette.responses import StreamingResponse
from app.api.dependencies import get_query_service
from app.api.schemas.query_schema import QuerySchema
from app.services.query_service import QueryService

query_router = APIRouter()


# # 视频流模拟函数--生成器函数
# async def fake_video_streamer():
#     for i in range(10):
#         yield f"data: stage:{i} \n\n"
#         await anyio.sleep(1)
#
#
# @query_router.get("/")
# async def main():
#     return StreamingResponse(fake_video_streamer(),media_type="text/event-stream")
#

# 定义查询接口路由实例（前缀/路由组可根据实际配置）
@query_router.post("/api/query")
async def query(query: QuerySchema,service:QueryService=Depends(get_query_service)):
    # 调用查询服务处理业务逻辑
    # 返回SSE流式响应（text/event-stream为SSE协议标准媒体类型）
    return StreamingResponse(service.query(query.query), media_type="text/event-stream")