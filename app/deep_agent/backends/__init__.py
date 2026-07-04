"""Deep Agent 可插拔后端模块。

提供自定义存储后端实现，支持将 Agent 文件系统对接外部存储。
"""

from app.deep_agent.backends.minio_backend import MinIOBackend

__all__ = ["MinIOBackend"]
