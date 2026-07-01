"""图表分析接口 Schema 定义。

v2 增强：
- FieldMeta：字段分类（时间/分类/数值），供前端渲染配置面板
- ChartConfig：用户配置（X轴主维度、分类筛选、Y轴指标多选）
- ChartRequest 支持可选 chart_config，实现两阶段分析
- ChartResponse 新增 fields 字段元数据 + config 当前生效配置
"""

from typing import Any, Optional

from pydantic import BaseModel, Field


# ============================================================
# 字段元数据
# ============================================================

class FieldMeta(BaseModel):
    """单个字段的元数据。

    供前端配置面板渲染字段选择器。
    """
    name: str = Field(..., description="字段名（列名）")
    type: str = Field(..., description="字段类型：'time' | 'category' | 'numeric'")
    sample_values: list[str] = Field(
        default_factory=list,
        description="采样值（分类字段返回所有唯一值，时间/数值返回前5个示例）"
    )
    unit: Optional[str] = Field(
        None,
        description="数值字段的单位（从列名或数据中提取，如'万'、'元'、'个'）"
    )


class FieldInfo(BaseModel):
    """字段分类信息（三组：时间、分类、数值）。

    字段按设计规则 §5.1 分为三组：
    - time_fields: 可作 X 轴主维度的日期列
    - category_fields: 可作筛选条件的分类列
    - numeric_fields: 可作 Y 轴指标的数值列
    """
    time_fields: list[FieldMeta] = Field(
        default_factory=list,
        description="📅 时间字段（可作X轴主维度）"
    )
    category_fields: list[FieldMeta] = Field(
        default_factory=list,
        description="🏷️ 分类字段（可作筛选条件）"
    )
    numeric_fields: list[FieldMeta] = Field(
        default_factory=list,
        description="📊 数值字段（可作Y轴指标）"
    )


# ============================================================
# 筛选配置
# ============================================================

class CategoryFilter(BaseModel):
    """分类筛选配置。

    对应设计规则 §1.3：最多选1个分类字段 + 具体值。
    区域/省份等分类字段平级互斥。
    """
    field: str = Field(..., description="分类字段名（如'区域'）")
    value: str = Field(..., description="筛选的具体值（如'华北'）")


# ============================================================
# 图表配置
# ============================================================

class ChartConfig(BaseModel):
    """用户图表配置。

    对应设计规则 §5.2 配置面板：
    - x_axis: X轴主维度（时间 > 分类）
    - category_filter: 分类筛选（可选，最多1个，维度+具体值）
    - y_axes: Y轴指标（1~2个）

    注意：前后端字段名约定为中文列名。
    """
    x_axis: str = Field(..., description="X轴主维度字段名")
    category_filter: Optional[CategoryFilter] = Field(
        None,
        description="分类筛选条件（可选，最多1个）"
    )
    y_axes: list[str] = Field(
        ...,
        min_length=1,
        max_length=2,
        description="Y轴数值指标字段名列表（1~2个）"
    )


# ============================================================
# 折线图 v2 — 控制元数据（折线图设计规则 §12）
# ============================================================

class LineChartMeta(BaseModel):
    """折线图控制元数据（供前端交互面板使用）。

    对应折线图设计规则：
    - §3 场景分类：S1(单线趋势) / S2(多指标对比) / S3(多维度对比)
    - §5 维度选择器：dimensionValues + defaultDimensions
    - §6 指标选择器：metricCols + defaultMetrics
    - §4 时间轴：totalDataPoints + wasAggregated + aggregationLevel
    """
    type: str = Field(default="line", description="判别字段，固定为 'line'（供前端 discriminated union）")
    scenario: str = Field(..., description="场景编号：'S1' | 'S2' | 'S3'")
    time_col: str = Field(..., description="时间轴字段名")
    dimension_col: Optional[str] = Field(None, description="维度字段名（仅 S3）")
    metric_cols: list[str] = Field(..., description="数值指标字段名列表")
    dimension_values: list[str] = Field(
        default_factory=list,
        description="维度值列表（仅 S3，按数值总和降序排列）"
    )
    metric_labels: dict[str, str] = Field(
        default_factory=dict,
        description="指标列名 → 显示标签映射（S2 使用）"
    )
    default_dimensions: list[str] = Field(
        default_factory=list,
        description="默认选中的维度值（S3：总数≤5全选，6-8取Top5）"
    )
    default_metrics: list[str] = Field(
        default_factory=list,
        description="默认选中的指标列名（S2：按优先级最多3个）"
    )
    total_data_points: int = Field(0, description="原始数据点总数")
    was_aggregated: bool = Field(False, description="是否执行了时间聚合")
    aggregation_level: Optional[str] = Field(
        None,
        description="聚合粒度：'week' | 'month' | 'quarter'"
    )
    raw_data: list[dict] = Field(
        default_factory=list,
        description="全量原始数据（供前端本地过滤，§10.2）"
    )


# ============================================================
# 请求 / 响应
# ============================================================

class ChartRequest(BaseModel):
    """图表分析请求体。

    支持两阶段模式：
    1. 初次请求：仅传 task_id → 后端自动推断最佳配置 + 返回字段元数据
    2. 用户配置后：传 task_id + chart_config → 按用户配置生成图表
    """
    task_id: str = Field(..., description="查询任务 ID（来自 SSE result.task_id）")
    chart_config: Optional[ChartConfig] = Field(
        None,
        description="用户自定义图表配置（可选）。不传时自动推断"
    )


class ChartResponse(BaseModel):
    """图表分析响应体（v2 增强）。

    新增字段：
    - fields: 字段分类元数据，供前端渲染配置面板
    - config: 当前生效的图表配置（自动推断的或用户指定的）
    """
    analyzable: bool = Field(..., description="是否可图表化")
    reason: Optional[str] = Field(None, description="不可图表化时的原因说明")
    fields: Optional[FieldInfo] = Field(
        None,
        description="字段分类元数据（可图表化时返回，供前端配置面板使用）"
    )
    config: Optional[ChartConfig] = Field(
        None,
        description="当前生效的图表配置"
    )
    charts: dict[str, Any] = Field(
        default_factory=dict,
        description="图表配置映射（键为图表类型名如 'bar'，值为 {label, data: ECharts option}）"
    )
    query_text: Optional[str] = Field(None, description="当前任务对应的用户原始问题")
