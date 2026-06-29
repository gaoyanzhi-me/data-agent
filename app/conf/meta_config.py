from dataclasses import dataclass
from pathlib import Path

from omegaconf import OmegaConf


# ==================== 字段信息配置模型 ====================
@dataclass
class ColumnConfig:
    name: str
    role: str
    description: str
    alias: list[str]
    sync: bool

# ==================== 表信息配置模型 ====================
@dataclass
class TableConfig:
    name: str
    role: str
    description: str
    columns: list[ColumnConfig]

# ==================== 指标信息配置模型 ====================
@dataclass
class MetricConfig:
    name: str
    description: str
    relevant_columns: list[str]
    alias: list[str]

# ==================== 元数据的总配置模型 ====================
@dataclass
class MetaConfig:
    tables: list[TableConfig]
    metrics: list[MetricConfig]

# 得到yaml配置文件的绝对路径
_yaml_path = Path(__file__).parents[2] / "conf/meta_config.yaml"

# 根据路径加载配置文件数据 =》DictConfig对象
_yaml_data = OmegaConf.load(_yaml_path)

# 将数据转换为MetaConfig类型的对象
meta_config: MetaConfig = OmegaConf.to_object(OmegaConf.merge(MetaConfig, _yaml_data))


def get_column_cn_name_map() -> dict[str, str]:
    """构建英文列名 → 中文显示名的映射。

    取每个字段 alias 列表的第一项作为中文显示名。
    用于 execute_sql_tool 输出表格时将列头从英文转为中文。
    """
    mapping: dict[str, str] = {}
    for table in meta_config.tables:
        for col in table.columns:
            if col.alias:
                mapping[col.name] = col.alias[0]
    return mapping