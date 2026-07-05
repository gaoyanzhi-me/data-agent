"""MinIO Backend — 将 Agent 文件系统对接 MinIO 对象存储。

基于 deepagents BackendProtocol 实现，支持将 Agent 的虚拟文件（特别是
/memories/ 目录下的长期记忆文件）持久化到 MinIO 对象存储。

设计说明：
- 每个文件对应 MinIO 中的一个对象，key = 去掉前导 / 的文件路径
- 文件元数据（created_at, modified_at）存储在 MinIO 对象的自定义 headers 中
- 目录是虚拟的 —— 通过列举对象前缀推断
- 配合 CompositeBackend 使用：/memories/ → MinIO，其他 → StateBackend

用法示例（注释掉的启用代码见 agent.py）：

    from app.deep_agent.backends import MinIOBackend
    from app.conf.app_config import app_config

    backend = MinIOBackend(
        endpoint=app_config.minio.endpoint,
        access_key=app_config.minio.access_key,
        secret_key=app_config.minio.secret_key,
        bucket_name=app_config.minio.bucket_name,
    )
"""

from __future__ import annotations

import io
import json
from typing import TYPE_CHECKING, Any

from minio import Minio

from deepagents.backends.protocol import (
    BackendProtocol,
    EditResult,
    FileDownloadResponse,
    FileInfo,
    FileUploadResponse,
    GrepMatch,
    WriteResult,
)
from deepagents.backends.utils import (
    _glob_search_files,
    create_file_data,
    file_data_to_string,
    format_read_response,
    grep_matches_from_files,
    perform_string_replacement,
    update_file_data,
)

if TYPE_CHECKING:
    pass


class MinIOBackend(BackendProtocol):
    """MinIO 对象存储后端 —— 实现 BackendProtocol。

    将 Agent 虚拟文件系统映射到 MinIO 对象存储。每个文件作为独立对象存储，
    key 为去掉前导 / 的路径。文件数据格式与 deepagents 标准一致：

        {
            "content": ["line1", "line2", ...],
            "created_at": "ISO 8601",
            "modified_at": "ISO 8601",
        }

    Attributes:
        _client: MinIO 客户端实例（延迟初始化）
        _endpoint: MinIO 服务地址
        _access_key: 访问密钥
        _secret_key: 私有密钥
        _bucket: Bucket 名称
        _secure: 是否使用 HTTPS
    """

    # MinIO 自定义元数据 header 前缀（x-amz-meta- 是 S3 协议规范）
    _META_PREFIX = "x-amz-meta-"
    _META_CREATED_AT = f"{_META_PREFIX}created-at"
    _META_MODIFIED_AT = f"{_META_PREFIX}modified-at"

    def __init__(
        self,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket_name: str,
        *,
        secure: bool = False,
        prefix: str = "",
    ):
        """初始化 MinIO 后端。

        Args:
            endpoint: MinIO 服务地址，如 "192.168.10.110:9000"
            access_key: MinIO 访问密钥
            secret_key: MinIO 私有密钥
            bucket_name: Bucket 名称（需预先创建）
            secure: 是否使用 HTTPS（内网部署建议 False）
            prefix: 对象 key 前缀（可选，如 "agent-workspace/"）
        """
        self._endpoint = endpoint
        self._access_key = access_key
        self._secret_key = secret_key
        self._bucket = bucket_name
        self._secure = secure
        self._prefix = prefix.rstrip("/") + "/" if prefix else ""
        self._client = None  # 延迟初始化

    def _get_client(self):
        """延迟初始化 MinIO 客户端（避免连接开销）。"""
        if self._client is None:
            self._client = Minio(
                endpoint=self._endpoint,
                access_key=self._access_key,
                secret_key=self._secret_key,
                secure=self._secure,
            )
            # 确保 bucket 存在
            if not self._client.bucket_exists(self._bucket):
                self._client.make_bucket(self._bucket)
        return self._client

    # ── 路径映射 ──────────────────────────────────────────────

    def _to_object_key(self, file_path: str) -> str:
        """将虚拟文件路径转换为 MinIO 对象 key。

        /memories/AGENTS.md → memories/AGENTS.md（或带 prefix）
        """
        path = file_path.lstrip("/")
        return f"{self._prefix}{path}"

    def _from_object_key(self, object_key: str) -> str:
        """将 MinIO 对象 key 还原为虚拟文件路径。"""
        if object_key.startswith(self._prefix):
            object_key = object_key[len(self._prefix):]
        return f"/{object_key}"

    def _ensure_dir_path(self, object_key: str) -> str:
        """确保目录路径以 / 结尾。"""
        return object_key if object_key.endswith("/") else object_key + "/"

    # ── 元数据编解码 ──────────────────────────────────────────

    def _encode_file_data(self, file_data: dict[str, Any]) -> bytes:
        """将 file_data dict 编码为 JSON bytes。"""
        return json.dumps(file_data, ensure_ascii=False).encode("utf-8")

    def _decode_file_data(self, raw: bytes) -> dict[str, Any]:
        """将 JSON bytes 解码为 file_data dict。"""
        return json.loads(raw.decode("utf-8"))

    def _get_metadata(self, file_data: dict[str, Any]) -> dict[str, str]:
        """从 file_data 中提取 MinIO 对象自定义元数据。"""
        return {
            self._META_CREATED_AT: file_data.get("created_at", ""),
            self._META_MODIFIED_AT: file_data.get("modified_at", ""),
        }

    def _file_data_from_object(self, data: bytes, metadata: dict[str, str] | None = None) -> dict[str, Any]:
        """从对象数据和元数据重建 file_data。"""
        file_data = self._decode_file_data(data)
        # 如果对象有自定义元数据，用其覆盖（比 JSON 内的更权威）
        if metadata:
            created_at = metadata.get(self._META_CREATED_AT, "")
            modified_at = metadata.get(self._META_MODIFIED_AT, "")
            if created_at:
                file_data["created_at"] = created_at
            if modified_at:
                file_data["modified_at"] = modified_at
        return file_data

    # ── 文件列举 ──────────────────────────────────────────────

    def ls_info(self, path: str) -> list[FileInfo]:
        """列出目录下的文件和子目录（非递归）。

        Args:
            path: 绝对路径目录，如 "/memories/"

        Returns:
            FileInfo 列表，目录带尾部 / 和 is_dir=True
        """
        client = self._get_client()
        dir_key = self._to_object_key(path)
        dir_key = self._ensure_dir_path(dir_key)

        infos: list[FileInfo] = []
        subdirs: set[str] = set()

        objects = client.list_objects(
            self._bucket,
            prefix=dir_key,
            recursive=False,
        )

        for obj in objects:
            # object_name 相对于 dir_key 的部分
            relative = obj.object_name[len(dir_key):]

            if not relative:
                continue  # 跳过目录标记对象自身

            if obj.is_dir or relative.endswith("/"):
                subdir_name = relative.rstrip("/")
                subdirs.add(f"{self._from_object_key(dir_key)}{subdir_name}/")
            else:
                # 这是一个文件
                try:
                    stat = client.stat_object(self._bucket, obj.object_name)
                    # 尝试读取文件数据以获取大小
                    data = client.get_object(self._bucket, obj.object_name)
                    raw = data.read()
                    data.close()
                    file_data = self._decode_file_data(raw)
                except Exception:
                    file_data = {"content": [], "created_at": "", "modified_at": ""}

                size = len("\n".join(file_data.get("content", [])))
                infos.append({
                    "path": self._from_object_key(obj.object_name),
                    "is_dir": False,
                    "size": int(size),
                    "modified_at": file_data.get("modified_at", ""),
                })

        # 添加子目录
        for subdir in sorted(subdirs):
            infos.append({
                "path": subdir,
                "is_dir": True,
                "size": 0,
                "modified_at": "",
            })

        infos.sort(key=lambda x: x.get("path", ""))
        return infos

    # ── 读取 ──────────────────────────────────────────────────

    def read(
        self,
        file_path: str,
        offset: int = 0,
        limit: int = 2000,
    ) -> str:
        """读取文件内容（带行号）。

        Args:
            file_path: 绝对路径
            offset: 起始行偏移（0-indexed）
            limit: 最大返回行数

        Returns:
            带行号格式化的文件内容，或错误消息
        """
        client = self._get_client()
        object_key = self._to_object_key(file_path)

        try:
            data = client.get_object(self._bucket, object_key)
            raw = data.read()
            data.close()
            file_data = self._decode_file_data(raw)
            return format_read_response(file_data, offset, limit)
        except Exception as e:
            error_msg = str(e)
            if "NoSuchKey" in error_msg or "not found" in error_msg.lower():
                return f"Error: File '{file_path}' not found"
            return f"Error: {error_msg}"

    # ── 写入 ──────────────────────────────────────────────────

    def write(
        self,
        file_path: str,
        content: str,
    ) -> WriteResult:
        """创建新文件（文件已存在则报错）。

        Args:
            file_path: 绝对路径
            content: 文件内容字符串

        Returns:
            WriteResult（外部存储 files_update=None）
        """
        client = self._get_client()
        object_key = self._to_object_key(file_path)

        # 检查文件是否已存在
        try:
            client.stat_object(self._bucket, object_key)
            return WriteResult(
                error=f"Cannot write to {file_path} because it already exists. "
                       f"Read and then make an edit, or write to a new path."
            )
        except Exception:
            pass  # 文件不存在，可以创建

        file_data = create_file_data(content)
        raw = self._encode_file_data(file_data)
        metadata = self._get_metadata(file_data)

        client.put_object(
            self._bucket,
            object_key,
            io.BytesIO(raw),
            length=len(raw),
            metadata=metadata,
        )
        return WriteResult(path=file_path, files_update=None)

    # ── 编辑 ──────────────────────────────────────────────────

    def edit(
        self,
        file_path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> EditResult:
        """编辑文件（精确字符串替换）。

        Args:
            file_path: 绝对路径
            old_string: 要查找并替换的字符串
            new_string: 替换后的字符串
            replace_all: 是否替换所有匹配

        Returns:
            EditResult（外部存储 files_update=None）
        """
        client = self._get_client()
        object_key = self._to_object_key(file_path)

        # 读取现有文件
        try:
            data = client.get_object(self._bucket, object_key)
            raw = data.read()
            data.close()
            file_data = self._decode_file_data(raw)
        except Exception:
            return EditResult(error=f"Error: File '{file_path}' not found")

        content = file_data_to_string(file_data)
        result = perform_string_replacement(content, old_string, new_string, replace_all)

        if isinstance(result, str):
            return EditResult(error=result)

        new_content, occurrences = result
        new_file_data = update_file_data(file_data, new_content)
        raw = self._encode_file_data(new_file_data)
        metadata = self._get_metadata(new_file_data)

        client.put_object(
            self._bucket,
            object_key,
            io.BytesIO(raw),
            length=len(raw),
            metadata=metadata,
        )
        return EditResult(path=file_path, files_update=None, occurrences=int(occurrences))

    # ── 批量上传 / 下载 ────────────────────────────────────────

    def upload_files(self, files: list[tuple[str, bytes]]) -> list[FileUploadResponse]:
        """批量上传文件。

        Args:
            files: (path, content_bytes) 列表

        Returns:
            每个文件的 FileUploadResponse
        """
        client = self._get_client()
        responses: list[FileUploadResponse] = []

        for path, content in files:
            object_key = self._to_object_key(path)
            try:
                file_data = create_file_data(content.decode("utf-8"))
                raw = self._encode_file_data(file_data)
                metadata = self._get_metadata(file_data)

                client.put_object(
                    self._bucket,
                    object_key,
                    io.BytesIO(raw),
                    length=len(raw),
                    metadata=metadata,
                )
                responses.append(FileUploadResponse(path=path, error=None))
            except Exception as e:
                responses.append(FileUploadResponse(path=path, error=str(e)))

        return responses

    def download_files(self, paths: list[str]) -> list[FileDownloadResponse]:
        """批量下载文件。

        Args:
            paths: 文件路径列表

        Returns:
            每个文件的 FileDownloadResponse
        """
        client = self._get_client()
        responses: list[FileDownloadResponse] = []

        for path in paths:
            object_key = self._to_object_key(path)
            try:
                data = client.get_object(self._bucket, object_key)
                raw = data.read()
                data.close()
                # 解码 JSON → file_data → 转纯文本（与 StateBackend 行为一致）
                file_data = self._decode_file_data(raw)
                content_str = file_data_to_string(file_data)
                content_bytes = content_str.encode("utf-8")
                responses.append(FileDownloadResponse(path=path, content=content_bytes, error=None))
            except Exception as e:
                error_msg = str(e)
                if "NoSuchKey" in error_msg or "not found" in error_msg.lower():
                    responses.append(FileDownloadResponse(path=path, content=None, error="file_not_found"))
                else:
                    responses.append(FileDownloadResponse(path=path, content=None, error="permission_denied"))

        return responses

    # ── 搜索 ──────────────────────────────────────────────────

    def grep_raw(
        self,
        pattern: str,
        path: str | None = None,
        glob: str | None = None,
    ) -> list[GrepMatch] | str:
        """在所有文件中搜索文字模式。

        Args:
            pattern: 要搜索的文字（非正则）
            path: 搜索目录路径，None 表示全部
            glob: glob 文件名过滤

        Returns:
            GrepMatch 列表或错误消息
        """
        client = self._get_client()
        search_prefix = self._to_object_key(path) if path else self._prefix

        # 收集所有文件数据
        files: dict[str, Any] = {}
        objects = client.list_objects(
            self._bucket,
            prefix=search_prefix,
            recursive=True,
        )

        for obj in objects:
            if obj.is_dir:
                continue
            try:
                data = client.get_object(self._bucket, obj.object_name)
                raw = data.read()
                data.close()
                file_data = self._decode_file_data(raw)
                files[self._from_object_key(obj.object_name)] = file_data
            except Exception:
                continue

        return grep_matches_from_files(files, pattern, path or "/", glob)

    # ── Glob ─────────────────────────────────────────────────

    def glob_info(self, pattern: str, path: str = "/") -> list[FileInfo]:
        """按 glob 模式匹配文件。

        Args:
            pattern: glob 模式
            path: 搜索基准目录

        Returns:
            匹配的文件 FileInfo 列表
        """
        client = self._get_client()
        search_prefix = self._to_object_key(path) if path else self._prefix

        # 收集所有文件数据
        files: dict[str, Any] = {}
        objects = client.list_objects(
            self._bucket,
            prefix=search_prefix,
            recursive=True,
        )

        for obj in objects:
            if obj.is_dir:
                continue
            try:
                data = client.get_object(self._bucket, obj.object_name)
                raw = data.read()
                data.close()
                file_data = self._decode_file_data(raw)
                files[self._from_object_key(obj.object_name)] = file_data
            except Exception:
                continue

        result = _glob_search_files(files, pattern, path)
        if result == "No files found":
            return []

        paths = result.split("\n")
        infos: list[FileInfo] = []
        for p in paths:
            fd = files.get(p)
            size = len("\n".join(fd.get("content", []))) if fd else 0
            infos.append({
                "path": p,
                "is_dir": False,
                "size": int(size),
                "modified_at": fd.get("modified_at", "") if fd else "",
            })
        return infos


__all__ = ["MinIOBackend"]
