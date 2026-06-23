from dataclasses import dataclass
from pathlib import Path

from omegaconf import OmegaConf


@dataclass
class FileConfig:
    enable: str
    level: str


# 定义结构化配置类
@dataclass
class TextConfig:
    name: str
    age: int
    height: float
    file: FileConfig


# 指定配置文件路径
_file_path = Path(__file__).parents[2] / 'conf' / 'text_config.yaml'
# 加载yaml配置文件内容
_context = OmegaConf.load(_file_path)
# 合并并生成对象
text_config: TextConfig = OmegaConf.to_object(OmegaConf.merge(TextConfig, _context))
