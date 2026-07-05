import os
from dataclasses import dataclass
from pathlib import Path

from omegaconf import OmegaConf


def _load_dotenv(env_path: Path) -> None:
    """加载 .env 文件并将 KEY=VALUE 注入 os.environ（不覆盖已有环境变量）。

    仅在本地开发时使用。生产环境（Docker/systemd）通过外部机制注入环境变量，
    不需要依赖 .env 文件。
    """
    if not env_path.exists():
        return
    with open(env_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip()
            # 不覆盖已设置的环境变量（生产环境优先）
            os.environ.setdefault(key, value)


# 在加载配置前注入 .env → 确保 OmegaConf ${oc.env:VAR} 能解析到值
_load_dotenv(Path(__file__).parents[2] / ".env")


# 日志配置
@dataclass
class File:
    enable: bool
    level: str
    path: str
    rotation: str
    retention: str


@dataclass
class Console:
    enable: bool
    level: str


@dataclass
class LoggingConfig:
    file: File
    console: Console


# 数据库配置
@dataclass
class DBConfig:
    host: str
    port: int
    user: str
    password: str
    database: str


@dataclass
class QdrantConfig:
    host: str
    port: int
    embedding_size: int


@dataclass
class EmbeddingConfig:
    host: str
    port: int
    model: str
    batch_size: int


@dataclass
class ESConfig:
    host: str
    port: int
    index_name: str


@dataclass
class LLMConfig:
    openai_api_base: str
    main_model_name: str
    fast_model_name: str
    api_key: str
    temperature: float


@dataclass
class MinIOConfig:
    endpoint: str
    access_key: str
    secret_key: str
    bucket_name: str
    memories_dir: str


@dataclass
class AppConfig:
    logging: LoggingConfig
    db_meta: DBConfig
    db_dw: DBConfig
    qdrant: QdrantConfig
    embedding: EmbeddingConfig
    es: ESConfig
    llm: LLMConfig
    minio: MinIOConfig


_config_file = Path(__file__).parents[2] / 'conf' / 'app_config.yaml'
_context = OmegaConf.load(_config_file)
app_config: AppConfig = OmegaConf.to_object(OmegaConf.merge(AppConfig, _context))
