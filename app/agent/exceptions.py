"""
统一自定义异常类

涵盖导入流程与查询流程的异常层级，支持统一错误处理与错误追踪。
"""


class ProcessError(Exception):
    """流程基础异常（导入/查询通用）"""

    def __init__(self, message: str, node_name: str = "", cause: Exception = None):
        self.node_name = node_name
        self.cause = cause
        super().__init__(message)

    def __str__(self):
        parts = []
        if self.node_name:
            parts.append(f"[{self.node_name}]")
        parts.append(super().__str__())
        if self.cause:
            parts.append(f"(原因: {self.cause})")
        return " ".join(parts)


class StateFieldError(ProcessError):
    """状态字段错误。

    从 state 中获取必需字段缺失、为空或类型不符时抛出。

    Attributes:
        field_name: 缺失或无效的字段名称。
        expected_type: 期望的字段类型（可选）。
    """

    def __init__(
            self,
            node_name: str = "",
            field_name: str = "",
            expected_type: type = None,
            message: str = "",
            cause: Exception = None,
    ):
        self.field_name = field_name
        self.expected_type = expected_type
        if not message:
            message = f"状态字段 '{field_name}' 缺失或无效"
            if expected_type:
                message += f"，期望类型: {expected_type.__name__}"
        super().__init__(message, node_name=node_name, cause=cause)


class ConfigurationError(ProcessError):
    """配置错误：环境变量缺失或配置值无效"""
    pass


class EmbeddingError(ProcessError):
    """向量化错误：模型调用失败、向量生成异常"""
    pass


class LLMError(ProcessError):
    """LLM 调用错误：API 调用失败、响应解析失败"""
    pass


class StorageError(ProcessError):
    """存储错误：数据库操作失败"""
    pass


class QdRantError(StorageError):
    """QdRant 存储错误"""
    pass


class EsError(StorageError):
    """Elasticsearch 存储错误"""
    pass


class MysqlError(StorageError):
    """Mysql 存储错误"""
    pass


class ValidationError(ProcessError):
    """数据验证错误：输入数据不符合预期"""
    pass


class SearchError(ProcessError):
    """搜索错误：向量搜索、混合搜索或网络搜索失败"""
    pass
