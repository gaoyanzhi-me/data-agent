"""Deep Agent 配置。

包含 Agent 的配置参数：LLM 参数、max_turns、interrupt 开关等。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class DeepAgentConfig:
    """Deep Agent 配置类。
    
    包含所有可配置的参数，支持从 YAML 配置文件加载。
    """
    
    # LLM 配置
    model_name: str = "deepseek-ai/DeepSeek-V4-Pro"
    openai_api_base: str = "https://api.siliconflow.cn/v1/"
    api_key: str = ""
    temperature: float = 0.0
    max_tokens: int = 4096
    
    # Agent 配置
    max_turns: int = 20  # 最大 Agent 循环轮数（防止无限循环）
    recursion_limit: int = 50  # LangGraph 图执行步数上限（默认 25 不够 NL2SQL）
    interrupt_on: dict = field(default_factory=lambda: {"execute_sql": True})
    
    # 长期记忆配置（暂不启用 → Phase 4 预留）
    enable_memory: bool = False  # 长期记忆开关
    memory_store_type: str = "memory"  # "memory" | "sqlite" | "postgres"
    memory_store_path: str = ""  # SQLite/Postgres 存储路径

    # 上下文管理配置（Phase 4）
    use_virtual_filesystem: bool = True  # 是否使用虚拟文件系统卸载大结果
    context_max_tokens: int = 16000  # 主 Agent 上下文 token 上限（超过后卸载到文件）
    file_workspace: str = "/workspace"  # 虚拟文件系统工作目录

    # 子智能体配置
    enable_sub_agents: bool = True  # 是否启用 Sub-Agent
    sub_agent_max_turns: int = 5  # 每个 Sub-Agent 的最大轮数
    
    # 检索配置
    recall_top_k: int = 10  # 召回结果数量上限
    score_threshold: float = 0.5  # 相似度阈值
    
    @classmethod
    def from_app_config(cls) -> DeepAgentConfig:
        """从 app_config 加载配置"""
        from app.conf.app_config import app_config as _app_config
        
        return cls(
            model_name=_app_config.llm.model_name,
            openai_api_base=_app_config.llm.openai_api_base,
            api_key=_app_config.llm.api_key,
            temperature=0.0,
            max_tokens=4096,
            max_turns=20,
            recursion_limit=50,
            interrupt_on={"execute_sql": True},
            enable_memory=False,  # Phase 4: 长期记忆暂不启用
            memory_store_type="memory",
            memory_store_path="",
            use_virtual_filesystem=True,  # Phase 4: 启用虚拟文件系统
            context_max_tokens=16000,
            file_workspace="/workspace",
            enable_sub_agents=True,
            sub_agent_max_turns=5,
            recall_top_k=10,
            score_threshold=0.5,
        )


__all__ = ["DeepAgentConfig"]
