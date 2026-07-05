"""Deep Agent 配置。

包含 Agent 的配置参数：LLM 参数、max_turns、interrupt 开关等。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.conf.app_config import app_config as _app_config


@dataclass
class DeepAgentConfig:
    """Deep Agent 配置类。
    
    包含所有可配置的参数，支持从 YAML 配置文件加载。
    """

    # LLM 配置
    main_model_name: str = _app_config.llm.main_model_name  # 主 Agent 决策用
    fast_model_name: str = _app_config.llm.fast_model_name  # Sub-Agent + 简单工具用
    openai_api_base: str = _app_config.llm.openai_api_base
    api_key: str = _app_config.llm.api_key
    temperature: float = _app_config.llm.temperature  # LLM 请求温度
    max_tokens: int = 4096

    # Agent 配置
    max_turns: int = 10  # 最大 Agent 循环轮数（正常流程 5 轮，10 轮有充裕余量防超时）
    recursion_limit: int = 150  # LangGraph 图执行步数上限（LangGraph 默认 25，deepagents 中间件消耗更多步数，需显式传入）
    interrupt_on: dict = field(default_factory=lambda: {"execute_sql_tool": True})  # deepagents 级别中断配置

    # 长期记忆配置（已启用：MinIO 保存 + 加载）
    enable_memory: bool = True  # 长期记忆开关
    memory_store_type: str = "minio"  # "memory" | "sqlite" | "postgres" | "minio"
    memory_store_path: str = ""  # SQLite/Postgres 存储路径（minio 不需要，MinIO 配置见 app_config.minio）
    memory_load_enabled: bool = True  # 是否加载已保存的记忆（True=完整记忆，首次运行 MinIO 无文件时静默跳过）
    memory_sources: list = field(default_factory=lambda: ["/memories/AGENTS.md"])  # 静态默认值（实际由 _get_memory_sources() 动态列出 MinIO 中的 AGENTS-*.md 文件）

    # 上下文管理配置（Phase 4）
    use_virtual_filesystem: bool = False  # 不使用虚拟文件系统（简化流程，提速）
    context_max_tokens: int = 16000  # 主 Agent 上下文 token 上限（超过后卸载到文件）
    file_workspace: str = "/workspace"  # 虚拟文件系统工作目录

    # 子智能体配置
    enable_sub_agents: bool = True  # 是否启用 Sub-Agent
    sub_agent_max_turns: int = 1  # 每个 Sub-Agent 的最大轮数（1 = 单次调用工具后直接返回，禁止重试）

    # 检索配置
    recall_top_k: int = 5  # 召回结果数量上限
    score_threshold: float = 0.5  # 相似度阈值

    # L2 缓存配置
    l2_match_threshold: float = 0.75  # L2 向量匹配 cosine 阈值

    @classmethod
    def from_app_config(cls) -> DeepAgentConfig:
        """从 app_config 加载配置。所有 LLM 字段的类默认值已引用 _app_config。"""
        return cls()


__all__ = ["DeepAgentConfig"]
