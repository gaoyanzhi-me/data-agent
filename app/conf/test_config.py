from pathlib import Path
from typing import Optional
import yaml
from omegaconf import OmegaConf
from pydantic.dataclasses import dataclass


# ==================== 日志配置模型 ====================

@dataclass
class FileLog:
    enable: bool
    level: str
    path: str
    rotation: str
    retention: str


@dataclass
class ConsoleLog:
    enable: bool
    level: str


@dataclass
class Logging:
    file: FileLog
    console: ConsoleLog


# ==================== 数据库配置模型 ====================

@dataclass
class Database:
    host: str
    port: int
    user: str
    password: str
    database: str


# ==================== Qdrant 配置模型 ====================

@dataclass
class Qdrant:
    host: str
    port: int
    embedding_size: int


# ==================== Embedding 配置模型 ====================

@dataclass
class Embedding:
    host: str
    port: int
    model: str


# ==================== ES 配置模型 ====================

@dataclass
class Es:
    host: str
    port: int
    index_name: str


# ==================== LLM 配置模型 ====================

@dataclass
class Llm:
    model_name: str
    api_key: str


# ==================== 根配置模型 ====================

@dataclass
class App:
    logging: Logging
    db_meta: Database
    db_dw: Database
    qdrant: Qdrant
    embedding: Embedding
    es: Es
    llm: Llm


# ==================== 测试用模型 ====================

@dataclass
class Person:
    name: str
    age: int
    height: float

# ==================== 以下为测试代码 ====================

# ---------- test_config.yaml 相关 ----------

# 得到yaml配置文件的绝对路径
yaml_path = Path(__file__).parents[2] / "conf/test_config.yaml"

# 根据路径加载配置文件数据 =》DictConfig对象
yaml_data = OmegaConf.load(yaml_path)

# 将数据转换为Person类型的对象
# OmegaConf.to_object(_yaml_data)   # 不可以，生成的是字典
person: Person = OmegaConf.to_object(OmegaConf.merge(yaml_data, Person))

# 输出
print(person, type(person))
print(person.name)


def load_by_omega():
    # 得到yaml配置文件的绝对路径
    _yaml_path = Path(__file__).parents[2] / "conf/test_config.yaml"
    # 根据路径加载配置文件数据 =》DictConfig对象
    _yaml_data = OmegaConf.load(_yaml_path)
    print(_yaml_data, type(_yaml_data))

    result = [
        OmegaConf.to_object(OmegaConf.merge(item, Person))
        for item in _yaml_data
    ]
    print(result, type(result))


def load_by_yaml():
    # 得到yaml配置文件的绝对路径
    _yaml_path = Path(__file__).parents[2] / "conf/test_config.yaml"

    # 打开yaml文件
    with open(_yaml_path, "r", encoding="utf-8") as file_stream:
        # 加载yaml文件的内容
        _yaml_data = yaml.safe_load(file_stream)
        # 读取配置的内容
        print(_yaml_data, type(_yaml_data))
        print(_yaml_data["name"])


# ---------- app_config.yaml 相关 ----------

def load_app_config() -> App:
    """加载主配置文件并转换为 App 对象"""
    yaml_path = Path(__file__).parents[2] / "conf/app_config.yaml"
    yaml_data = OmegaConf.load(yaml_path)
    app_config: App = OmegaConf.to_object(
        OmegaConf.merge(App, yaml_data)
    )
    return app_config


if __name__ == "__main__":
    config = load_app_config()
    print(config, type(config))
    print(f"db_meta.host={config.db_meta.host}")
    print(f"llm.model_name={config.llm.model_name}")
    print(f"es.index_name={config.es.index_name}")