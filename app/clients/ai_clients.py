import threading
from typing import Optional

from langchain_openai import ChatOpenAI
from openai import OpenAI

from app.conf.app_config import app_config
from app.core.log import logger


class AIClients():
    """AI 模型类客户端（单例模式，按参数组合分别缓存）。"""

    # ── OpenAI（非聊天，保留）──────────────────────────────────
    _openai_client: Optional[OpenAI] = None
    _openai_lock = threading.Lock()

    # ── ChatOpenAI（按 (model_name, response_format, max_tokens) 缓存）────
    _llm_instances: dict[tuple, ChatOpenAI] = {}
    _llm_lock = threading.Lock()

    # ── LLM ────────────────────────────────────────────────────
    @classmethod
    def get_llm_client(
            cls,
            model_name: Optional[str] = None,
            response_format: bool = True,
            max_tokens: Optional[int] = None,
    ) -> ChatOpenAI:
        """获取 ChatOpenAI 客户端单例。

        按 ``(model_name, response_format, max_tokens)`` 分别缓存，
        相同参数组合只创建一次。

        参数：
            model_name: 模型名。为 None 时使用主模型（app_config.llm.main_model_name）
            response_format: 是否启用 JSON 输出模式
            max_tokens: 最大输出 token 数（None 表示不限制）

        返回：
            缓存的 ChatOpenAI 实例
        """
        if model_name is None:
            model_name = app_config.llm.main_model_name
        key = (model_name, response_format, max_tokens)
        with cls._llm_lock:
            if key not in cls._llm_instances:
                cls._llm_instances[key] = cls._create_llm_client(
                    model_name, response_format, max_tokens,
                )
            return cls._llm_instances[key]

    @classmethod
    def _create_llm_client(
            cls,
            model_name: str,
            response_format: bool,
            max_tokens: Optional[int],
    ) -> ChatOpenAI:
        """创建 ChatOpenAI 实例。"""
        try:
            api_key = app_config.llm.api_key
            base_url = app_config.llm.openai_api_base

            kwargs: dict = {}
            if response_format:
                kwargs["model_kwargs"] = {
                    "response_format": {"type": "json_object"}
                }
            if max_tokens is not None:
                kwargs["max_tokens"] = max_tokens

            client = ChatOpenAI(
                model_name=model_name,
                temperature=app_config.llm.temperature,
                openai_api_key=api_key,
                openai_api_base=base_url,
                **kwargs,
            )
            logger.info(
                "OpenAI LLM 客户端初始化成功 (model={}, response_format={}, max_tokens={})",
                model_name, response_format, max_tokens,
            )
            return client

        except Exception as e:
            raise ConnectionError(f"OpenAI 连接失败: {e}") from e


if __name__ == "__main__":
    client = AIClients.get_llm_client(model_name=app_config.llm.fast_model_name, response_format=False, max_tokens=1024)
    stream = client.stream("你是谁？")
    for chunk in stream:
        content = chunk.content
        if content:
            print(content, end="")
