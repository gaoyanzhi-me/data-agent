import threading
from typing import Optional

from langchain_openai import ChatOpenAI
from openai import OpenAI

from app.conf.app_config import app_config
from app.core.log import logger


class AIClients():
    """AI 模型类客户端"""

    _openai_client: Optional[OpenAI] = None
    _openai_lock = threading.Lock()

    _openai_llm_response_text_client: Optional[ChatOpenAI] = None
    _openai_llm_response_text_lock = threading.Lock()

    _openai_llm_response_json_client: Optional[ChatOpenAI] = None
    _openai_llm_response_json_lock = threading.Lock()

    # ── LLM ──
    @classmethod
    def get_llm_client(cls, response_format: bool = True) -> ChatOpenAI:
        if response_format:
            return cls._get_or_create("_openai_llm_response_json_client", cls._openai_llm_response_json_lock,
                                      lambda: cls._create_llm_client(response_format))
        else:
            return cls._get_or_create("_openai_llm_response_text_client", cls._openai_llm_response_text_lock,
                                      lambda: cls._create_llm_client(response_format))

    # ── LLM ──
    @classmethod
    def _create_llm_client(cls, response_format) -> ChatOpenAI:
        try:
            api_key = app_config.llm.api_key
            base_url = app_config.llm.openai_api_base
            model_name = app_config.llm.model_name

            model_kwargs = {}
            if response_format:
                model_kwargs['response_format'] = {"type": "json_object"}

            llm_client = ChatOpenAI(
                model_name=model_name,
                temperature=0,
                openai_api_key=api_key,
                openai_api_base=base_url,
                model_kwargs=model_kwargs
            )
            logger.info(f"OpenAI LLM 客户端初始化成功")
            return llm_client

        except Exception as e:
            raise ConnectionError(f"OpenAI 连接失败: {e}") from e

    @classmethod
    def _get_or_create(cls, attr_name: str, lock: threading.Lock, factory):
        """
        双重检查锁的通用模板。
        Args:
            attr_name: 类属性名（如 "_minio_client"）
            lock: 对应的线程锁
            factory: 无参工厂函数，返回客户端实例

        Returns:
            缓存的或新创建的客户端实例
        """
        # 第一次检查（无锁，快速路径）
        instance = getattr(cls, attr_name, None)
        if instance is not None:
            return instance

        with lock:
            # 第二次检查（持锁，防并发重复创建）
            instance = getattr(cls, attr_name, None)
            if instance is not None:
                return instance

            instance = factory()
            setattr(cls, attr_name, instance)
            return instance
