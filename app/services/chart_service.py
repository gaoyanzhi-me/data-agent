"""ChartService — 图表分析服务 v2。

完整实现「柱形图设计规则」所有规范：
- X轴规则（§1）：时间优先，可切换，分类筛选（最多1个）
- Y轴规则（§2）：最多2个指标，量纲一致→分组柱状图，不一致→双Y轴+折线
- 节点数量规则（§3）：上限31，超限→时间聚合 / Top31+其他
- 版面与交互规则（§4）：<15 水平标签，16-31 旋转45°，>20 dataZoom（前40%）
- 视觉规范（§4.3）：柱宽40%/25%，圆角[4,4,0,0]，颜色 #5470C6/#91CC75
- 配置UI规则（§5）：字段分类（时间/分类/数值），配置面板联动

架构：
- ColumnType 枚举：列类型推断
- ChartAnalyzer：规则引擎（字段元数据 → 自动配置 → ECharts option）
- ChartService：业务编排（取 SQL → 执行 → 分析）
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta
from enum import Enum
from typing import Any

from app.api.schemas.chart_schema import (
    CategoryFilter,
    ChartConfig,
    FieldInfo,
    FieldMeta,
    LineChartMeta,
)
from app.clients.mysql_client_manager import mysql_client_manager_dw, mysql_client_manager_meta
from app.core.log import logger
from app.repositories.mysql.chat_mysql_repository import ChatMysqlRepository
from app.repositories.mysql.dw_mysql_repository import DwMySQLRepository
from skills.nl2sql.scripts.sql_rules import check_non_select_statement


class ChartAnalysisError(Exception):
    """图表分析异常。"""
    pass


class ColumnType(Enum):
    NUMERIC = "numeric"     # 全是 int/float
    TIME = "time"           # 列名含 date/time/月/年/周，或值匹配日期格式
    CATEGORY = "category"   # 非数值、非时间、唯一值数 2-50
    TEXT = "text"           # 唯一值太多或纯文本（不适合做轴）


# ============================================================
# 单位提取工具
# ============================================================

_UNIT_PATTERNS: list[tuple[str, str]] = [
    (r"万", "万"), (r"万元", "万元"), (r"亿", "亿"), (r"亿元", "亿元"),
    (r"元", "元"), (r"分", "分"), (r"个", "个"), (r"件", "件"),
    (r"次", "次"), (r"笔", "笔"), (r"%", "%"), (r"率", "%"),
    (r"量", "量"), (r"额", "额"), (r"金额", "元"), (r"数量", "个"),
    (r"金额", "元"), (r"均价", "元"), (r"单价", "元"),
]


def _extract_unit(col_name: str) -> str | None:
    """从列名中提取单位。"""
    for pattern, unit in _UNIT_PATTERNS:
        if re.search(pattern, col_name):
            return unit
    return None


def _has_same_unit(unit_a: str | None, unit_b: str | None) -> bool:
    """判断两个单位是否量纲一致（共用左Y轴）。"""
    if unit_a is None and unit_b is None:
        return True
    if unit_a is not None and unit_b is not None:
        # 同属金额类 → 量纲一致
        money_units = {"元", "万元", "亿元", "万", "亿"}
        if unit_a in money_units and unit_b in money_units:
            return True
        return unit_a == unit_b
    return False


# ============================================================
# ChartAnalyzer — 规则引擎 v2
# ============================================================

class ChartAnalyzer:
    """图表分析规则引擎 v2。

    实现「柱形图设计规则」全部规范。

    输入：row data（list[dict]）
    输出：
        {
            "analyzable": bool,
            "fields": FieldInfo,         # 字段分类元数据
            "config": ChartConfig,       # 自动推断 / 用户指定的配置
            "charts": {                  # ECharts option 数据
                "bar": {"label": "柱形图", "data": {...echarts option...}},
                "line": {...},
                "pie": {...},
            },
        }
    """

    # ------ 视觉规范常量（§4.3） ------
    COLOR_SINGLE = "#5470C6"
    COLOR_DUAL_PRIMARY = "#5470C6"
    COLOR_DUAL_SECONDARY = "#91CC75"
    BAR_WIDTH_SINGLE = "40%"
    BAR_WIDTH_DUAL = "25%"
    BAR_GAP_SINGLE = "30%"
    BAR_GAP_DUAL = "10%"
    BAR_BORDER_RADIUS = [4, 4, 0, 0]
    MAX_NODES = 31           # §3.1 硬性上限
    LABEL_ROTATE_THRESHOLD = 15  # §4.1 标签旋转阈值
    DATAZOOM_THRESHOLD = 20      # §4.2 dataZoom 启用阈值
    DATAZOOM_DEFAULT_RANGE = 40  # §4.2 默认显示前40%

    # ------ 饼图规范常量（饼图设计规则） ------
    PIE_COLORS = [
        "#5470C6", "#91CC75", "#FAC858", "#EE6666", "#73C0DE",
        "#3BA272", "#FC8452", "#9A60B4", "#EA7CCC",
    ]
    PIE_MAX_CATEGORIES = 10         # 饼图类别数上限
    PIE_MIN_CATEGORIES = 2          # 饼图类别数下限
    PIE_SMALL_MERGE_THRESHOLD = 8   # >8 个类别时触发小类别合并
    PIE_SMALL_PCT = 0.03            # 占比 <3% 合并为"其他"
    PIE_MAX_TIMEPOINTS = 12         # 时间轴模式时间点上限
    PIE_MAX_ROWS = 50               # 时间轴模式数据行数上限

    def __init__(self, data: list[dict]):
        if not data:
            raise ChartAnalysisError("数据为空，无法分析")
        self.data = data
        self.columns = list(data[0].keys())
        self.column_types: dict[str, ColumnType] = {}

    # ================================================================
    # 主入口
    # ================================================================

    def analyze(self, user_config: ChartConfig | None = None) -> dict:
        """执行完整分析流程。

        参数：
            user_config: 用户自定义配置（可选）。传 None 则自动推断。

        返回：dict（analyzable + fields + config + charts）
        """
        # Step 1: 列类型推断
        self.column_types = self._infer_column_types()

        # Step 2: 提取字段元数据（供前端配置面板）
        fields = self._extract_field_info()

        # Step 3: 基础可图表化判断
        num_cols = [f.name for f in fields.numeric_fields]
        cat_cols = [f.name for f in fields.category_fields]
        time_cols = [f.name for f in fields.time_fields]

        if not num_cols:
            return {
                "analyzable": False,
                "reason": "查询结果中无数值列，无法生成图表",
                "fields": fields,
                "config": None,
                "charts": {},
            }

        # Step 4: 确定图表配置（用户配置优先于自动推断）
        if user_config:
            config = user_config
        else:
            config = self._auto_select_config(fields, num_cols, cat_cols, time_cols)

        # Step 5: 按配置生成图表
        charts = self._generate_charts(config, fields)

        return {
            "analyzable": True,
            "reason": None,
            "fields": fields,
            "config": config,
            "charts": charts,
        }

    # ================================================================
    # Step 1: 列类型推断
    # ================================================================

    def _infer_column_types(self) -> dict[str, ColumnType]:
        """推断每列的数据类型。"""
        types: dict[str, ColumnType] = {}
        for col in self.columns:
            types[col] = self._infer_single_column(col)
        return types

    def _infer_single_column(self, col: str) -> ColumnType:
        """推断单列类型。优先级：TIME > NUMERIC > CATEGORY / TEXT"""
        values = [row.get(col) for row in self.data]

        if self._is_time_column(col, values):
            return ColumnType.TIME

        if self._is_numeric_column(values):
            return ColumnType.NUMERIC

        unique_values = set(str(v) for v in values if v is not None)
        unique_count = len(unique_values)

        if 2 <= unique_count <= 50:
            return ColumnType.CATEGORY

        return ColumnType.TEXT

    def _is_time_column(self, col_name: str, values: list) -> bool:
        """检查是否为时间列（列名关键词 + 值格式匹配）。"""
        time_keywords = ("date", "time", "月", "年", "周", "日期", "时间")
        col_lower = col_name.lower()
        if any(kw in col_lower for kw in time_keywords):
            return True

        date_pattern = re.compile(r'^\d{4}[-/]\d{1,2}([-/]\d{1,2})?')
        time_pattern = re.compile(r'^\d{4}[-/]\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{1,2}')
        match_count = 0
        for v in values:
            if v is None:
                continue
            s = str(v)
            if time_pattern.match(s) or date_pattern.match(s):
                match_count += 1
        if len(values) > 0 and match_count > len(values) * 0.5:
            return True
        return False

    def _is_numeric_column(self, values: list) -> bool:
        """检查是否为纯数值列。"""
        if not values:
            return False
        for v in values:
            if v is None:
                continue
            if isinstance(v, bool):
                return False
            if isinstance(v, (int, float)):
                continue
            try:
                float(v)
            except (ValueError, TypeError):
                return False
        return True

    # ================================================================
    # Step 2: 字段元数据提取
    # ================================================================

    def _extract_field_info(self) -> FieldInfo:
        """提取字段分类元数据（§5.1）。

        按三组分类：time / category / numeric，
        每组包含字段名、类型、采样值、单位（数值字段）。
        """
        time_fields: list[FieldMeta] = []
        category_fields: list[FieldMeta] = []
        numeric_fields: list[FieldMeta] = []

        for col in self.columns:
            col_type = self.column_types[col]
            values = [row.get(col) for row in self.data]

            if col_type == ColumnType.TIME:
                # 时间字段：取前5个示例值
                sample = [str(v) for v in values[:5] if v is not None]
                time_fields.append(FieldMeta(
                    name=col, type="time", sample_values=sample,
                ))
            elif col_type == ColumnType.CATEGORY:
                # 分类字段：返回所有唯一值（供筛选下拉框）
                unique_vals = list(dict.fromkeys(
                    str(v) for v in values if v is not None
                ))
                category_fields.append(FieldMeta(
                    name=col, type="category", sample_values=unique_vals,
                ))
            elif col_type == ColumnType.NUMERIC:
                # 数值字段：提取单位 + 前5个示例值
                unit = _extract_unit(col)
                sample = [str(v) for v in values[:5] if v is not None]
                numeric_fields.append(FieldMeta(
                    name=col, type="numeric", unit=unit, sample_values=sample,
                ))

        return FieldInfo(
            time_fields=time_fields,
            category_fields=category_fields,
            numeric_fields=numeric_fields,
        )

    # ================================================================
    # Step 4: 自动推断配置
    # ================================================================

    def _auto_select_config(
        self,
        fields: FieldInfo,
        num_cols: list[str],
        cat_cols: list[str],
        time_cols: list[str],
    ) -> ChartConfig:
        """自动推断最佳图表配置。

        规则（§6 判定流程图）：
        - X轴主维度：时间字段 > 分类字段（§1.1）
        - 分类筛选：默认不选
        - Y轴指标：前2个数值字段（§2.1）
        """
        # X轴主维度：时间优先
        if time_cols:
            x_axis = time_cols[0]
        elif cat_cols:
            x_axis = cat_cols[0]
        else:
            # 无时间无分类：降级到第一个数值字段（罕见，但兜底）
            x_axis = num_cols[0] if num_cols else self.columns[0]

        # Y轴指标：前2个数值字段（至多2个）
        y_axes = num_cols[:2]

        return ChartConfig(
            x_axis=x_axis,
            category_filter=None,
            y_axes=y_axes,
        )

    # ================================================================
    # Step 5: 生成图表
    # ================================================================

    def _generate_charts(self, config: ChartConfig, fields: FieldInfo) -> dict:
        """根据配置生成所有适配图表类型的 ECharts 数据。"""
        charts: dict[str, dict] = {}
        row_count = len(self.data)

        num_col_names = [f.name for f in fields.numeric_fields]
        cat_col_names = [f.name for f in fields.category_fields]
        time_col_names = [f.name for f in fields.time_fields]

        # 判断 X 轴是时间还是分类
        x_is_time = config.x_axis in time_col_names

        # ---- 数据预处理：应用分类筛选 + 超限处理 ----
        chart_data = self._prepare_chart_data(config, x_is_time)

        if not chart_data:
            return {}

        node_count = len(chart_data)

        # ---- 柱形图 -----
        bar_config = {
            "x_field": config.x_axis,
            "y_fields": config.y_axes,
            "x_is_time": x_is_time,
            "node_count": node_count,
            "original_count": len(self.data),
            "was_aggregated": node_count != len(self.data),
            "was_truncated": False,
        }
        bar_result = self._generate_bar_echarts(chart_data, config, fields, bar_config)
        if bar_result:
            charts["bar"] = bar_result

        # ---- 折线图 v2（折线图设计规则 §3-§11）-----
        line_analyzer = LineChartAnalyzer(
            data=self.data,
            columns=list(self.data[0].keys()) if self.data else [],
            column_types=self.column_types,
            fields=fields,
        )
        line_result = line_analyzer.analyze()
        if line_result:
            charts["line"] = line_result

        # ---- 饼图（v2：3模式规则引擎，见饼图设计规则 §3）-----
        pie_result = self._generate_pie_echarts(fields, row_count)
        if pie_result:
            charts["pie"] = pie_result

        return charts

    def _prepare_chart_data(
        self, config: ChartConfig, x_is_time: bool
    ) -> list[dict]:
        """数据预处理：分类筛选 + 超限处理（§1.3, §3.2）。

        返回按 X 轴分组聚合后的数据列表。
        """
        data = self.data

        # 1. 分类筛选（§1.3）：如果选了筛选条件，预过滤数据
        if config.category_filter:
            cf = config.category_filter
            data = [
                row for row in data
                if str(row.get(cf.field)) == cf.value
            ]
            if not data:
                return []

        # 2. 按 X 轴分组，聚合 Y 轴指标（SUM）
        #    对 SQL GROUP BY 结果通常无需再聚合，但原始数据可能需要
        aggregated: dict[str, dict] = {}
        for row in data:
            key = str(row.get(config.x_axis))
            if key not in aggregated:
                aggregated[key] = {config.x_axis: key}
                for y_col in config.y_axes:
                    aggregated[key][y_col] = 0
            for y_col in config.y_axes:
                aggregated[key][y_col] += self._to_number(row.get(y_col))

        chart_data = list(aggregated.values())

        # 3. 超限处理（§3.2）
        node_count = len(chart_data)
        if node_count <= self.MAX_NODES:
            return chart_data

        if x_is_time:
            # 时间字段：自动向上聚合（日→月，月→年）
            return self._aggregate_time_data(chart_data, config)
        else:
            # 分类字段：按数值降序取 Top 31，其余归入"其他"
            return self._truncate_category_data(chart_data, config)

    def _aggregate_time_data(
        self, chart_data: list[dict], config: ChartConfig
    ) -> list[dict]:
        """时间字段超限时自动向上聚合（§3.2）。

        策略：日→月（按月汇总），已按月则→年（按年汇总）。
        """
        # 尝试解析时间格式
        date_re = re.compile(r'^(\d{4})[-/](\d{1,2})([-/](\d{1,2}))?')
        parsed: list[tuple[datetime, dict]] = []
        for row in chart_data:
            key = str(row.get(config.x_axis))
            m = date_re.match(key)
            if m:
                y, mo = int(m.group(1)), int(m.group(2))
                d = int(m.group(4)) if m.group(4) else 1
                try:
                    dt = datetime(y, mo, d)
                    parsed.append((dt, row))
                except ValueError:
                    continue

        if not parsed:
            return chart_data[:self.MAX_NODES]  # 无法解析，直接截断

        # 判断当前粒度
        has_day = any(r[0].day != 1 for r in parsed)

        if has_day:
            # 日→月聚合：按月汇总
            monthly: dict[str, dict] = {}
            for dt, row in parsed:
                m_key = dt.strftime("%Y-%m")
                if m_key not in monthly:
                    monthly[m_key] = {config.x_axis: m_key}
                    for y_col in config.y_axes:
                        monthly[m_key][y_col] = 0
                for y_col in config.y_axes:
                    monthly[m_key][y_col] += self._to_number(row.get(y_col))
            result = list(monthly.values())
            logger.info("ChartAnalyzer: 日→月聚合，{} → {} 条", len(chart_data), len(result))
            return result
        else:
            # 月→年聚合：按年汇总
            yearly: dict[str, dict] = {}
            for dt, row in parsed:
                y_key = dt.strftime("%Y")
                if y_key not in yearly:
                    yearly[y_key] = {config.x_axis: y_key}
                    for y_col in config.y_axes:
                        yearly[y_key][y_col] = 0
                for y_col in config.y_axes:
                    yearly[y_key][y_col] += self._to_number(row.get(y_col))
            result = list(yearly.values())
            logger.info("ChartAnalyzer: 月→年聚合，{} → {} 条", len(chart_data), len(result))
            return result

    def _truncate_category_data(
        self, chart_data: list[dict], config: ChartConfig
    ) -> list[dict]:
        """分类字段超限时取 Top 31 + 归入"其他"（§3.2）。"""
        # 按第一个 Y 轴指标降序排序
        primary_y = config.y_axes[0]
        sorted_data = sorted(
            chart_data,
            key=lambda r: self._to_number(r.get(primary_y)),
            reverse=True,
        )

        if len(sorted_data) <= self.MAX_NODES:
            return sorted_data

        top = sorted_data[:self.MAX_NODES]
        rest = sorted_data[self.MAX_NODES:]

        # 聚合"其他"
        other_row = {config.x_axis: "其他"}
        for y_col in config.y_axes:
            other_row[y_col] = sum(self._to_number(r.get(y_col)) for r in rest)
        top.append(other_row)

        logger.info(
            "ChartAnalyzer: 分类Top31截断，{} → {} 条（+1 其他）",
            len(chart_data), len(top)
        )
        return top

    # ================================================================
    # ECharts option 生成
    # ================================================================

    def _generate_bar_echarts(
        self,
        chart_data: list[dict],
        config: ChartConfig,
        fields: FieldInfo,
        bar_config: dict,
    ) -> dict | None:
        """生成柱形图 ECharts option（完整视觉规范）。

        设计规则映射：
        - §2.2 单色/分组柱状图
        - §2.3 量纲一致→分组柱状图，不一致→双Y轴+第二指标折线
        - §4.1 标签旋转（>15节点）
        - §4.2 dataZoom（>20节点）
        - §4.3 柱宽/圆角/颜色
        """
        y_axes = config.y_axes
        x_field = config.x_axis
        node_count = len(chart_data)

        # ---- 判断单/双指标 + 量纲 -----
        if len(y_axes) == 1:
            return self._generate_single_bar(chart_data, config, node_count, x_field)

        # 双指标：判断量纲是否一致
        num_fields = {f.name: f for f in fields.numeric_fields}
        unit_a = num_fields.get(y_axes[0], FieldMeta(name="", type="numeric")).unit
        unit_b = num_fields.get(y_axes[1], FieldMeta(name="", type="numeric")).unit
        same_unit = _has_same_unit(unit_a, unit_b)

        if same_unit:
            return self._generate_grouped_bar(chart_data, config, node_count, x_field)
        else:
            return self._generate_dual_axis_bar(chart_data, config, node_count, x_field)

    def _generate_single_bar(
        self, chart_data: list[dict], config: ChartConfig, node_count: int, x_field: str
    ) -> dict:
        """单指标柱形图（§2.2）。"""
        y_field = config.y_axes[0]
        x_data = [str(row.get(x_field)) for row in chart_data]

        series = [{
            "name": y_field,
            "type": "bar",
            "barWidth": self.BAR_WIDTH_SINGLE,
            "barGap": self.BAR_GAP_SINGLE,
            "itemStyle": {
                "color": self.COLOR_SINGLE,
                "borderRadius": self.BAR_BORDER_RADIUS,
            },
            "data": [self._to_number(row.get(y_field)) for row in chart_data],
        }]

        return self._build_echarts_result(
            label="柱形图",
            x_field=x_field,
            y_fields=config.y_axes,
            x_data=x_data,
            series=series,
            node_count=node_count,
            is_dual_axis=False,
        )

    def _generate_grouped_bar(
        self, chart_data: list[dict], config: ChartConfig, node_count: int, x_field: str
    ) -> dict:
        """双指标分组柱形图（§2.2，量纲一致）。"""
        colors = [self.COLOR_DUAL_PRIMARY, self.COLOR_DUAL_SECONDARY]
        x_data = [str(row.get(x_field)) for row in chart_data]
        series = []
        for i, yf in enumerate(config.y_axes):
            series.append({
                "name": yf,
                "type": "bar",
                "barWidth": self.BAR_WIDTH_DUAL,
                "barGap": self.BAR_GAP_DUAL,
                "itemStyle": {
                    "color": colors[i % len(colors)],
                    "borderRadius": self.BAR_BORDER_RADIUS,
                },
                "data": [self._to_number(row.get(yf)) for row in chart_data],
            })

        return self._build_echarts_result(
            label="柱形图",
            x_field=x_field,
            y_fields=config.y_axes,
            x_data=x_data,
            series=series,
            node_count=node_count,
            is_dual_axis=False,
        )

    def _generate_dual_axis_bar(
        self, chart_data: list[dict], config: ChartConfig, node_count: int, x_field: str
    ) -> dict:
        """双指标、量纲不一致：左轴柱形图 + 右轴折线图（§2.3）。"""
        y1, y2 = config.y_axes[0], config.y_axes[1]
        x_data = [str(row.get(x_field)) for row in chart_data]

        bar_series = {
            "name": y1,
            "type": "bar",
            "barWidth": self.BAR_WIDTH_SINGLE,
            "barGap": self.BAR_GAP_SINGLE,
            "itemStyle": {
                "color": self.COLOR_SINGLE,
                "borderRadius": self.BAR_BORDER_RADIUS,
            },
            "data": [self._to_number(row.get(y1)) for row in chart_data],
        }
        line_series = {
            "name": y2,
            "type": "line",
            "yAxisIndex": 1,
            "smooth": True,
            "lineStyle": {"color": self.COLOR_DUAL_SECONDARY, "width": 2},
            "itemStyle": {"color": self.COLOR_DUAL_SECONDARY},
            "data": [self._to_number(row.get(y2)) for row in chart_data],
        }

        return self._build_echarts_result(
            label="柱形图",
            x_field=x_field,
            y_fields=config.y_axes,
            x_data=x_data,
            series=[bar_series, line_series],
            node_count=node_count,
            is_dual_axis=True,
        )

    def _build_echarts_result(
        self,
        label: str,
        x_field: str,
        y_fields: list[str],
        x_data: list[str],
        series: list[dict],
        node_count: int,
        is_dual_axis: bool,
    ) -> dict:
        """构建完整的 ECharts option + 元数据。

        统一的视觉规范应用点：
        - X轴标签旋转（§4.1）
        - dataZoom 滑块（§4.2）
        - 提示词（聚合/截断）
        """
        # ---- X轴标签旋转 ----
        x_axis_label: dict = {"interval": 0}
        if node_count > self.LABEL_ROTATE_THRESHOLD:
            x_axis_label["rotate"] = 45

        # ---- X轴配置 ----
        x_axis: dict[str, Any] = {
            "type": "category",
            "data": x_data,
            "name": x_field,
            "axisLabel": x_axis_label,
        }

        # ---- Y轴配置 ----
        if is_dual_axis:
            y_axes_config = [
                {
                    "type": "value",
                    "name": y_fields[0],
                    "nameTextStyle": {"color": self.COLOR_SINGLE},
                },
                {
                    "type": "value",
                    "name": y_fields[1],
                    "nameTextStyle": {"color": self.COLOR_DUAL_SECONDARY},
                },
            ]
        else:
            y_axes_config = [{"type": "value", "name": "数值"}]

        # ---- Grid 边距 ----
        grid_left = 80 if is_dual_axis else 70

        # ---- Title 副标题（提示词）-----
        subtitle_parts: list[str] = []
        if node_count > self.DATAZOOM_THRESHOLD:
            visible_range = max(1, int(node_count * self.DATAZOOM_DEFAULT_RANGE / 100))
            subtitle_parts.append(f"共 {node_count} 条，初始显示前 {visible_range} 条")
        subtitle = "  |  ".join(subtitle_parts) if subtitle_parts else ""

        # ---- 构建 option ----
        option: dict[str, Any] = {
            "title": {
                "text": label,
                "subtext": subtitle,
                "left": "center",
                "subtextStyle": {
                    "color": "#909399",
                    "fontSize": 12,
                },
            },
            "tooltip": {"trigger": "axis"},
            "legend": {
                "type": "scroll",
                "top": subtitle and 50 or 30,
            },
            "grid": {
                "left": grid_left,
                "right": 80 if is_dual_axis else 50,
                "bottom": node_count > self.DATAZOOM_THRESHOLD and 60 or 40,
                "top": subtitle and 90 or 80,
            },
            "xAxis": x_axis,
            "yAxis": y_axes_config,
            "series": series,
        }

        # ---- dataZoom（§4.2）-----
        if node_count > self.DATAZOOM_THRESHOLD:
            start_pct = 0
            end_pct = self.DATAZOOM_DEFAULT_RANGE
            option["dataZoom"] = [{
                "type": "slider",
                "show": True,
                "xAxisIndex": 0,
                "start": start_pct,
                "end": end_pct,
                "height": 20,
                "bottom": 8,
            }]

        return {
            "label": label,
            "x_field": x_field,
            "y_fields": y_fields,
            "data": option,
        }

    def _generate_line_echarts(self, config: dict) -> dict:
        """生成折线图 ECharts option。"""
        time_field = config["time_field"]
        value_fields = config["value_fields"]

        x_data = [str(row.get(time_field)) for row in self.data]
        series = []
        for vf in value_fields:
            series.append({
                "name": vf,
                "type": "line",
                "smooth": True,
                "data": [self._to_number(row.get(vf)) for row in self.data],
            })

        node_count = len(x_data)
        x_label = {"interval": 0}
        if node_count > self.LABEL_ROTATE_THRESHOLD:
            x_label["rotate"] = 45

        option: dict[str, Any] = {
            "title": {"text": "折线图", "left": "center"},
            "tooltip": {"trigger": "axis"},
            "legend": {"type": "scroll", "top": 30},
            "grid": {"left": 60, "right": 30, "bottom": 60, "top": 70},
            "xAxis": {"type": "category", "data": x_data, "name": time_field, "axisLabel": x_label},
            "yAxis": {"type": "value", "name": "数值"},
            "series": series,
        }

        if node_count > self.DATAZOOM_THRESHOLD:
            option["dataZoom"] = [{
                "type": "slider",
                "show": True,
                "start": 0,
                "end": self.DATAZOOM_DEFAULT_RANGE,
                "height": 20,
                "bottom": 8,
            }]

        return {
            "label": "折线图",
            "x_field": time_field,
            "y_fields": value_fields,
            "data": option,
        }

    # ================================================================
    # 饼图 v2：3模式规则引擎（饼图设计规则 §3-§7）
    # ================================================================

    def _generate_pie_echarts(self, fields: FieldInfo, row_count: int) -> dict | None:
        """饼图 v2 主入口：按设计规则 §3 判定模式并生成图表。

        三步流程：
        1. 模式判定（§3.2-§3.3）
        2. 数据校验（§7）
        3. 数据转换 + ECharts Option 生成（§4-§5）

        返回 dict 包含 label / data (ECharts option) / meta (前端控制数据)，
        或 None 表示不适合生成饼图。
        """
        # Step 1: 模式判定
        mode_info = self._determine_pie_mode(fields)
        if mode_info is None:
            return None

        mode = mode_info["mode"]

        # Step 2: 数据校验（§7）
        validation_error = self._validate_pie_data(mode_info, mode)
        if validation_error:
            logger.info("ChartAnalyzer: 饼图数据校验失败 → %s", validation_error)
            return None

        # Step 3: 按模式构建数据 + ECharts Option
        if mode == "time_series_pie":
            return self._build_time_series_pie(mode_info)
        elif mode == "value_selector_pie":
            return self._build_value_selector_pie(mode_info)
        else:  # single_pie
            return self._build_single_pie(mode_info)

    # ------ 模式判定（§3） ------

    def _determine_pie_mode(self, fields: FieldInfo) -> dict | None:
        """判定饼图模式（§3.2 判定逻辑 + §3.3 汇总表）。

        优先级：
        1. time_series_pie: TIME + CATEGORY + NUMERIC（每时间点类别2-10，行数≤50，时间点≤12）
        2. value_selector_pie: CATEGORY + NUMERIC(≥2)（2≤行数≤10）
        3. single_pie: CATEGORY + NUMERIC(=1)（2≤行数≤10）
        """
        time_cols = [f.name for f in fields.time_fields]
        cat_cols = [f.name for f in fields.category_fields]
        num_cols = [f.name for f in fields.numeric_fields]
        row_count = len(self.data)

        if not num_cols:
            return None

        # === 模式1：time_series_pie ===
        if time_cols and cat_cols and num_cols:
            time_col = time_cols[0]
            cat_col = cat_cols[0]

            # 检查每个时间点的类别数是否在 [2, 10] 范围内
            time_map: dict[str, set] = {}
            for row in self.data:
                tv = str(row.get(time_col, ""))
                cv = str(row.get(cat_col, ""))
                if tv not in time_map:
                    time_map[tv] = set()
                time_map[tv].add(cv)

            valid = True
            if len(time_map) > self.PIE_MAX_TIMEPOINTS or row_count > self.PIE_MAX_ROWS:
                valid = False
            else:
                for cats in time_map.values():
                    if len(cats) < self.PIE_MIN_CATEGORIES or len(cats) > self.PIE_MAX_CATEGORIES:
                        valid = False
                        break

            if valid:
                time_values = list(time_map.keys())
                return {
                    "mode": "time_series_pie",
                    "time_col": time_col,
                    "category_col": cat_col,
                    "value_col": num_cols[0],
                    "time_values": time_values,
                }

            # 降级：time_series_pie 不满足条件，尝试 value_selector_pie
            cat_unique = len(set(str(row.get(cat_col)) for row in self.data))
            has_multiple_num = len(num_cols) >= 2
            if has_multiple_num and self.PIE_MIN_CATEGORIES <= cat_unique <= self.PIE_MAX_CATEGORIES:
                logger.info(
                    "ChartAnalyzer: time_series_pie 降级为 value_selector_pie（时间点=%d, 行=%d）",
                    len(time_map), row_count,
                )
                return {
                    "mode": "value_selector_pie",
                    "category_col": cat_cols[0],
                    "value_cols": num_cols,
                }

            # 再降级：single_pie
            if len(num_cols) == 1 and self.PIE_MIN_CATEGORIES <= cat_unique <= self.PIE_MAX_CATEGORIES:
                logger.info(
                    "ChartAnalyzer: time_series_pie 降级为 single_pie（%s × %s, 类别=%d）",
                    time_col, num_cols[0], cat_unique,
                )
                return {
                    "mode": "single_pie",
                    "category_col": cat_cols[0],
                    "value_col": num_cols[0],
                }

        # === 模式2：value_selector_pie ===
        if not time_cols and cat_cols and len(num_cols) >= 2:
            if self.PIE_MIN_CATEGORIES <= row_count <= self.PIE_MAX_CATEGORIES:
                return {
                    "mode": "value_selector_pie",
                    "category_col": cat_cols[0],
                    "value_cols": num_cols,
                }

        # === 模式3：single_pie ===
        if not time_cols and cat_cols and len(num_cols) == 1:
            if self.PIE_MIN_CATEGORIES <= row_count <= self.PIE_MAX_CATEGORIES:
                return {
                    "mode": "single_pie",
                    "category_col": cat_cols[0],
                    "value_col": num_cols[0],
                }

        return None

    # ------ 数据校验（§7） ------

    def _validate_pie_data(self, mode_info: dict, mode: str) -> str | None:
        """校验饼图数据（§7.1 数据校验规则）。

        检查项：
        - 数值含负值 → 返回错误原因
        - 数值总和为零 → 返回错误原因
        - 类别数不足 → 返回错误原因

        返回 str = 错误原因，None = 校验通过。
        """
        if mode == "time_series_pie":
            value_col = mode_info["value_col"]
            for row in self.data:
                v = self._to_number(row.get(value_col))
                if v < 0:
                    return f"饼图不支持负值数据（{value_col}={v}）"
            total = sum(self._to_number(row.get(value_col)) for row in self.data)
            if total == 0:
                return "数值总和为零，无法生成饼图"
        elif mode == "value_selector_pie":
            for vc in mode_info["value_cols"]:
                has_negative = False
                total = 0
                for row in self.data:
                    val = self._to_number(row.get(vc))
                    if val < 0:
                        has_negative = True
                    total += val
                if has_negative:
                    return f"饼图不支持负值数据（{vc}列含负值）"
                if total == 0:
                    return f"数值总和为零（{vc}列），无法生成饼图"
        else:  # single_pie
            value_col = mode_info["value_col"]
            for row in self.data:
                v = self._to_number(row.get(value_col))
                if v < 0:
                    return f"饼图不支持负值数据（{value_col}={v}）"
            total = sum(self._to_number(row.get(value_col)) for row in self.data)
            if total == 0:
                return "数值总和为零，无法生成饼图"

        return None

    # ------ 模式1：time_series_pie（§4.1）------

    def _build_time_series_pie(self, mode_info: dict) -> dict:
        """构建时间轴切换饼图。

        数据转换规则（§4.1）：
        1. 按时间列分组
        2. 每个时间点下按类别列聚合数值
        3. 每个时间点内按数值降序排列
        4. 构建 { 时间点1: [数据], 时间点2: [数据], ... }
        5. 类别数 >8 时合并小类别（§7.2）
        """
        time_col = mode_info["time_col"]
        cat_col = mode_info["category_col"]
        val_col = mode_info["value_col"]
        time_values = mode_info["time_values"]

        # 按时间 + 类别聚合
        time_data: dict[str, dict[str, float]] = {}
        for row in self.data:
            tv = str(row.get(time_col, ""))
            cv = str(row.get(cat_col, ""))
            vv = self._to_number(row.get(val_col))

            if tv not in time_data:
                time_data[tv] = {}
            time_data[tv][cv] = time_data[tv].get(cv, 0) + vv

        # 每个时间点内按数值降序排列 + 小类别合并
        result: dict[str, list[dict]] = {}
        for tv in time_values:
            if tv not in time_data:
                continue
            items = [
                {"name": cat, "value": round(val, 2)}
                for cat, val in time_data[tv].items()
            ]
            items.sort(key=lambda x: x["value"], reverse=True)
            # 小类别合并（§7.2）：>8 个类别时，占比 < 3% 的合并为"其他"
            items = self._merge_small_categories(items)
            result[tv] = items

        default_time = time_values[-1] if time_values else ""

        # 构建默认 ECharts Option（默认显示最新时间点）
        default_data = result.get(default_time, list(result.values())[0] if result else [])
        option = self._build_pie_echarts_option(
            title=f"{default_time} 各{cat_col}{val_col}占比",
            subtitle=f"切换时间查看不同周期",
            value_col=val_col,
            pie_data=default_data,
        )

        return {
            "label": "饼图",
            "data": option,
            "meta": {
                "type": "pie",
                "mode": "time_series_pie",
                "time_col": time_col,
                "category_col": cat_col,
                "value_col": val_col,
                "time_values": list(result.keys()),
                "default_time": default_time,
                "time_data": result,
            },
        }

    # ------ 模式2：value_selector_pie（§4.2）------

    def _build_value_selector_pie(self, mode_info: dict) -> dict:
        """构建多数值切换饼图。

        数据转换规则（§4.2）：
        1. 每个数值列独立构建饼图数据
        2. 每个数值列内按数值降序排列
        3. 构建 { 数值列1: [数据], 数值列2: [数据], ... }
        4. 类别数 >8 时合并小类别（§7.2）
        """
        cat_col = mode_info["category_col"]
        val_cols = mode_info["value_cols"]

        value_data: dict[str, list[dict]] = {}
        for vc in val_cols:
            items: list[dict] = []
            for row in self.data:
                items.append({
                    "name": str(row.get(cat_col, "")),
                    "value": round(self._to_number(row.get(vc)), 2),
                })
            items.sort(key=lambda x: x["value"], reverse=True)
            items = self._merge_small_categories(items)
            value_data[vc] = items

        default_col = val_cols[0]

        # 构建默认 ECharts Option
        default_data = value_data.get(default_col, [])
        option = self._build_pie_echarts_option(
            title=f"各{cat_col}{default_col}占比",
            subtitle=f"切换维度查看不同指标",
            value_col=default_col,
            pie_data=default_data,
        )

        result: dict = {
            "label": "饼图",
            "data": option,
            "meta": {
                "type": "pie",
                "mode": "value_selector_pie",
                "category_col": cat_col,
                "value_cols": val_cols,
                "default_col": default_col,
                "value_data": value_data,
            },
        }

        # 附带时间信息（来自原始 mode_info 的降级场景）
        if "time_col" in mode_info:
            result["meta"]["time_col"] = mode_info["time_col"]

        return result

    # ------ 模式3：single_pie（§4.3）------

    def _build_single_pie(self, mode_info: dict) -> dict:
        """构建单饼图。

        转换规则（§4.3）：
        1. 按类别列分组汇总数值
        2. 按数值降序排列
        3. 类别数 >8 时合并小类别（§7.2）
        """
        cat_col = mode_info["category_col"]
        val_col = mode_info["value_col"]

        # 聚合
        aggregated: dict[str, float] = {}
        for row in self.data:
            cv = str(row.get(cat_col, ""))
            vv = self._to_number(row.get(val_col))
            aggregated[cv] = aggregated.get(cv, 0) + vv

        items = [
            {"name": cat, "value": round(val, 2)}
            for cat, val in aggregated.items()
        ]
        items.sort(key=lambda x: x["value"], reverse=True)
        items = self._merge_small_categories(items)

        option = self._build_pie_echarts_option(
            title=f"{val_col}按{cat_col}分布",
            subtitle=f"",
            value_col=val_col,
            pie_data=items,
        )

        return {
            "label": "饼图",
            "data": option,
            "meta": {
                "type": "pie",
                "mode": "single_pie",
                "category_col": cat_col,
                "value_col": val_col,
                "data": items,
            },
        }

    # ------ 小类别合并（§7.2）------

    def _merge_small_categories(self, items: list[dict]) -> list[dict]:
        """小类别合并规则（§7.2）。

        当类别数 > PIE_SMALL_MERGE_THRESHOLD 时，
        自动合并占比 < PIE_SMALL_PCT 的类别为"其他"。
        """
        if len(items) <= self.PIE_SMALL_MERGE_THRESHOLD:
            return items

        total = sum(item["value"] for item in items)
        if total == 0:
            return items

        threshold = total * self.PIE_SMALL_PCT
        main_items = [item for item in items if item["value"] >= threshold]
        small_items = [item for item in items if item["value"] < threshold]

        if not small_items:
            return items

        other_value = round(sum(item["value"] for item in small_items), 2)
        main_items.append({"name": "其他", "value": other_value})

        logger.info(
            "ChartAnalyzer: 饼图小类别合并，%d → %d（+1 其他），阈值=%.0f",
            len(items), len(main_items), threshold,
        )
        return main_items

    # ------ ECharts Option 构建（§5）------

    def _build_pie_echarts_option(
        self,
        title: str,
        subtitle: str,
        value_col: str,
        pie_data: list[dict],
    ) -> dict:
        """构建饼图 ECharts Option（§5.1-§5.4）。

        通用配置：
        - 颜色：9色板（§5.1）
        - tooltip：显示占比（§5.1）
        - legend：右侧垂直排列（§5.2）
        - series：环形饼图 radius ["40%","70%"]

        视觉规范：
        - 扇区圆角 borderRadius: 4
        - 白色边框分隔 borderColor: #fff, borderWidth: 2
        - 强调态阴影效果
        - 动画 cubicOut 800ms
        """
        total = round(sum(item["value"] for item in pie_data), 2)
        category_count = len(pie_data)

        # 构建完整 subtitle
        full_subtitle_parts: list[str] = []
        if subtitle:
            full_subtitle_parts.append(subtitle)
        full_subtitle_parts.append(f"总计: {total:,}  |  共{category_count}个类别")
        full_subtitle = "  |  ".join(full_subtitle_parts)

        legend_data = [item["name"] for item in pie_data]

        option: dict[str, Any] = {
            "color": self.PIE_COLORS,
            "title": {
                "text": title,
                "subtext": full_subtitle,
                "left": "center",
                "top": 10,
                "textStyle": {"fontSize": 18, "fontWeight": "bold"},
                "subtextStyle": {"fontSize": 13, "color": "#666"},
            },
            "tooltip": {
                "trigger": "item",
                "formatter": f"{{a}}<br/>{{b}}<br/>{value_col}: {{c}} ({{d}}%)",
                "backgroundColor": "rgba(255,255,255,0.95)",
                "borderColor": "#ccc",
                "borderWidth": 1,
                "padding": [10, 15],
            },
            "legend": {
                "orient": "vertical",
                "right": "5%",
                "top": "center",
                "itemWidth": 14,
                "itemHeight": 14,
                "data": legend_data,
            },
            "series": [{
                "name": value_col,
                "type": "pie",
                "radius": ["40%", "70%"],
                "center": ["45%", "55%"],
                "avoidLabelOverlap": True,
                "data": pie_data,
                "label": {
                    "show": True,
                    "formatter": "{b}\n{d}%",
                    "fontSize": 12,
                },
                "labelLine": {
                    "length": 15,
                    "length2": 10,
                },
                "itemStyle": {
                    "borderRadius": 4,
                    "borderColor": "#fff",
                    "borderWidth": 2,
                },
                "emphasis": {
                    "label": {
                        "show": True,
                        "fontSize": 16,
                        "fontWeight": "bold",
                    },
                    "itemStyle": {
                        "shadowBlur": 10,
                        "shadowOffsetX": 0,
                        "shadowColor": "rgba(0,0,0,0.2)",
                    },
                },
                "animationDuration": 800,
                "animationEasing": "cubicOut",
            }],
        }

        return option

    # ================================================================
    # 工具方法
    # ================================================================

    @staticmethod
    def _to_number(value: Any) -> int | float:
        """安全转换值为数字。"""
        if value is None:
            return 0
        if isinstance(value, (int, float)):
            return value
        try:
            return float(value)
        except (ValueError, TypeError):
            return 0


# ============================================================
# LineChartAnalyzer — 折线图规则引擎 v2
# ============================================================

class LineChartAnalyzer:
    """折线图规则引擎 v2。

    完整实现「折线图设计规则」所有规范：
    - §3 场景分类：S1(单线趋势) / S2(多指标对比) / S3(多维度对比)
    - §4 时间轴处理：>31数据点自动聚合（周/月/季度）
    - §5 维度选择器：S3场景下维度值排序+默认选中(Top5)
    - §6 指标选择器：S2场景下业务指标优先+多选(≤3)
    - §7 Y轴处理：多指标量纲差异≥5倍→双Y轴
    - §8 图表样式：8色板/2px线宽/圆形标记/smooth曲线/图例/title/tooltip
    - §9 数据预处理：空值插值填充/数据采样(>200等间隔至200)
    - §10 交互控制：时间范围/维度/指标选择器状态定义
    - §11 边界处理：水平直线/负值/异常值/时间不连续
    """

    # ------ 视觉规范常量（§8） ------
    LINE_COLORS = [
        "#5470C6", "#91CC75", "#FAC858", "#EE6666",
        "#73C0DE", "#3BA272", "#FC8452", "#9A60B4",
    ]
    LINE_WIDTH = 2
    MARKER_SIZE = 6
    SMOOTH_THRESHOLD = 10          # §8.2: ≥10数据点启用平滑曲线
    AREA_OPACITY = 0.2

    # ------ 数据点控制常量（§4, §9） ------
    MAX_NODES = 31                 # §4.1: X轴数据点上限
    DUAL_AXIS_RATIO = 5            # §7.2: 数值范围≥5倍启用双Y轴
    MAX_DIMENSION_SELECT = 5       # §5.4: 维度值最大选择数
    MAX_METRIC_SELECT = 3          # §6.3: 指标最大选择数
    DATAZOOM_THRESHOLD = 20        # §9.2: >20数据点启用dataZoom
    SAMPLING_THRESHOLD = 200       # §9.2: >200数据点触发等间隔采样
    LABEL_ROTATE_THRESHOLD = 15   # §4.2: >15标签旋转45°

    def __init__(
        self,
        data: list[dict],
        columns: list[str],
        column_types: dict[str, ColumnType],
        fields: FieldInfo,
    ):
        self.data = data
        self.columns = columns
        self.column_types = column_types
        self.fields = fields

        # 提取关键列名
        self.time_cols = [f.name for f in fields.time_fields]
        self.num_cols = [f.name for f in fields.numeric_fields]
        self.cat_cols = [f.name for f in fields.category_fields]

    # ================================================================
    # 主入口
    # ================================================================

    def analyze(self) -> dict | None:
        """执行完整折线图分析流程。

        返回：
            {
                "label": "折线图",
                "x_field": "...",
                "y_fields": [...],
                "data": {echarts option},
                "meta": LineChartMeta,  # 供前端 LineChartPanel 交互
            }
            或 None（不满足折线图条件时）
        """
        # Step 1: 前置条件检查（§2.2）
        error = self._check_prerequisites()
        if error:
            logger.info("LineChartAnalyzer: %s", error)
            return None

        # Step 2: 场景判定（§3）
        scenario, scenario_info = self._detect_scenario()
        logger.info("LineChartAnalyzer: 场景=%s", scenario)

        # Step 3: 数据预处理（§9）
        processed = self._preprocess_data(scenario, scenario_info)

        # Step 4: 生成 ECharts option（§4-§8）
        option = self._build_echarts_option(scenario, scenario_info, processed)

        # Step 5: 构建元数据（§10, §12）
        meta = self._build_meta(scenario, scenario_info, processed)

        return {
            "label": "折线图",
            "x_field": scenario_info["time_col"],
            "y_fields": scenario_info.get("selected_metrics", scenario_info.get("metric_cols", [])),
            "data": option,
            "meta": meta.model_dump(),
        }

    # ================================================================
    # Step 1: 前置条件检查（§2, §3.3）
    # ================================================================

    def _check_prerequisites(self) -> str | None:
        """检查折线图前置条件，返回 None 表示通过，返回 str 为错误原因。"""
        if not self.time_cols:
            return "折线图需要时间列作为X轴"
        if not self.num_cols:
            return "数据中无数值列，无法生成折线图"
        if len(self.data) < 3:
            return f"数据点过少（{len(self.data)}条），无法展示趋势"
        return None

    # ================================================================
    # Step 2: 场景判定（§3.1-§3.2）
    # ================================================================

    def _detect_scenario(self) -> tuple[str, dict]:
        """判定折线图场景（S1/S2/S3）。

        优先级：S3 > S2 > S1
        """
        time_col = self.time_cols[0]

        # 检查维度列（DIMENSION = category字段且唯一值2-8个）
        dimension_col = None
        dimension_values: list[str] = []
        for cat_name in self.cat_cols:
            unique_vals = list(dict.fromkeys(
                str(row.get(cat_name)) for row in self.data if row.get(cat_name) is not None
            ))
            if 2 <= len(unique_vals) <= 8:
                dimension_col = cat_name
                dimension_values = unique_vals
                break

        # ---- S3：多维度对比 ----
        if dimension_col and len(self.num_cols) >= 1:
            # 按数值总和降序排列维度值
            primary_metric = self._pick_default_metric()
            dim_sums: dict[str, float] = {}
            for row in self.data:
                dv = str(row.get(dimension_col, ""))
                dim_sums[dv] = dim_sums.get(dv, 0) + self._to_number(row.get(primary_metric))
            dimension_values.sort(key=lambda d: dim_sums.get(d, 0), reverse=True)

            # 默认选中（§5.3）
            n_values = len(dimension_values)
            if n_values <= 5:
                default_dims = list(dimension_values)
            elif n_values <= 8:
                default_dims = dimension_values[:5]
            else:
                default_dims = []  # >8 提示用户选择

            return "S3", {
                "time_col": time_col,
                "dimension_col": dimension_col,
                "metric_cols": self.num_cols,
                "selected_metrics": [primary_metric],
                "dimension_values": dimension_values,
                "default_dimensions": default_dims,
            }

        # ---- S2：多指标对比 ----
        if len(self.num_cols) >= 2:
            default_metrics = self._select_default_metrics()
            return "S2", {
                "time_col": time_col,
                "metric_cols": self.num_cols,
                "selected_metrics": default_metrics,
                "metric_labels": self._build_metric_labels(),
            }

        # ---- S1：单线趋势 ----
        return "S1", {
            "time_col": time_col,
            "metric_cols": [self._pick_default_metric()],
            "selected_metrics": [self._pick_default_metric()],
        }

    def _pick_default_metric(self) -> str:
        """按优先级选择默认指标（§6.2）。"""
        priority_keywords = ["总额", "总计", "合计", "金额", "收入", "销售额", "销量", "数量"]
        for kw in priority_keywords:
            for nc in self.num_cols:
                if kw in nc:
                    return nc
        # 数值总和最大
        max_sum = -1
        best = self.num_cols[0]
        for nc in self.num_cols:
            s = sum(self._to_number(row.get(nc)) for row in self.data)
            if s > max_sum:
                max_sum = s
                best = nc
        return best

    def _select_default_metrics(self) -> list[str]:
        """S2场景：选择默认展示的指标（最多3个，§6.3）。"""
        priority_keywords = [
            "总额", "总计", "合计", "金额", "收入", "销售额", "销量", "数量",
        ]
        selected: list[str] = []
        remaining = list(self.num_cols)

        # 按关键词优先级选
        for kw in priority_keywords:
            if len(selected) >= self.MAX_METRIC_SELECT:
                break
            for nc in list(remaining):
                if kw in nc and nc not in selected:
                    selected.append(nc)
                    remaining.remove(nc)
                    break

        # 补齐至最多3个
        for nc in remaining:
            if len(selected) >= self.MAX_METRIC_SELECT:
                break
            if nc not in selected:
                selected.append(nc)

        return selected

    def _build_metric_labels(self) -> dict[str, str]:
        """构建指标列名→显示标签映射。"""
        labels: dict[str, str] = {}
        for nc in self.num_cols:
            unit = _extract_unit(nc)
            labels[nc] = f"{nc}({unit})" if unit else nc
        return labels

    # ================================================================
    # Step 3: 数据预处理（§4, §9）
    # ================================================================

    def _preprocess_data(
        self, scenario: str, scenario_info: dict
    ) -> dict:
        """数据预处理：时间排序 + 空值填充 + 聚合 + 采样。

        返回：
            {
                "x_data": [...],         # 时间标签列表
                "series_data": {...},    # 场景特定数据
                "node_count": int,       # 数据点数
                "was_aggregated": bool,
                "aggregation_level": str|None,
                "was_sampled": bool,
                "raw_data": [...],       # 原始处理后数据
            }
        """
        time_col = scenario_info["time_col"]

        # 1. 按时间排序
        sorted_data = self._sort_by_time(self.data, time_col)

        # 2. 空值处理（§9.1）
        sorted_data = self._fill_null_values(sorted_data)

        # 3. 记录原始数据（供前端过滤）
        raw_data = sorted_data

        # 4. 时间聚合（§4.1）
        node_count = len(sorted_data)
        was_aggregated = False
        aggregation_level = None

        if node_count > self.MAX_NODES:
            sorted_data, aggregation_level = self._aggregate_time(
                sorted_data, time_col, scenario, scenario_info
            )
            was_aggregated = True
            node_count = len(sorted_data)

        # 5. 数据采样（§9.2）
        was_sampled = False
        if node_count > self.SAMPLING_THRESHOLD:
            sorted_data = self._sample_data(sorted_data)
            was_sampled = True
            node_count = len(sorted_data)
            logger.info("LineChartAnalyzer: 采样 %d → %d 条", len(raw_data), node_count)

        # 6. 构建 X 轴数据
        x_data = [str(row.get(time_col)) for row in sorted_data]

        # 7. 构建 series 数据（按场景）
        series_data = self._build_raw_series(scenario, scenario_info, sorted_data)

        return {
            "x_data": x_data,
            "series_data": series_data,
            "node_count": node_count,
            "was_aggregated": was_aggregated,
            "aggregation_level": aggregation_level,
            "was_sampled": was_sampled,
            "raw_data": raw_data,
        }

    def _sort_by_time(self, data: list[dict], time_col: str) -> list[dict]:
        """按时间列排序。"""
        def _parse(v: Any) -> str:
            s = str(v) if v is not None else ""
            # 补齐月/日不足位
            parts = s.replace("/", "-").split("-")
            return "-".join(p.zfill(2) if i > 0 else p for i, p in enumerate(parts))

        try:
            return sorted(data, key=lambda r: _parse(r.get(time_col)))
        except Exception:
            return list(data)

    def _fill_null_values(self, data: list[dict]) -> list[dict]:
        """空值处理（§9.1）：中间空值线性插值，首尾用最近有效值填充。"""
        for col in self.num_cols:
            values = [self._to_number(row.get(col)) if row.get(col) is not None else None
                      for row in data]
            n = len(values)

            # 查找首尾有效值
            first_valid = next((i for i, v in enumerate(values) if v is not None), None)
            last_valid = next((i for i, v in enumerate(reversed(values)) if v is not None), None)
            if last_valid is not None:
                last_valid = n - 1 - last_valid

            if first_valid is None:
                continue

            # 首部填充
            if first_valid > 0:
                fill_val = values[first_valid]
                for i in range(first_valid):
                    data[i][col] = fill_val

            # 尾部填充
            if last_valid is not None and last_valid < n - 1:
                fill_val = values[last_valid]
                for i in range(last_valid + 1, n):
                    data[i][col] = fill_val

            # 中间插值
            i = first_valid
            while i < n:
                if values[i] is None:
                    j = i + 1
                    while j < n and values[j] is None:
                        j += 1
                    if j >= n:
                        break
                    # 线性插值
                    start_val = values[i - 1]
                    end_val = values[j]
                    gap = j - i + 1
                    for k in range(i, j):
                        ratio = (k - i + 1) / gap
                        data[k][col] = start_val + (end_val - start_val) * ratio
                    i = j
                else:
                    i += 1

        return data

    def _aggregate_time(
        self,
        data: list[dict],
        time_col: str,
        scenario: str,
        scenario_info: dict,
    ) -> tuple[list[dict], str]:
        """时间聚合（§4.1）：32-90→按周，91-365→按月，>365→按季度。"""
        n = len(data)
        if n <= 90:
            return self._aggregate_by(data, time_col, "week", scenario, scenario_info), "week"
        elif n <= 365:
            return self._aggregate_by(data, time_col, "month", scenario, scenario_info), "month"
        else:
            return self._aggregate_by(data, time_col, "quarter", scenario, scenario_info), "quarter"

    def _aggregate_by(
        self,
        data: list[dict],
        time_col: str,
        level: str,
        scenario: str,
        scenario_info: dict,
    ) -> list[dict]:
        """按指定粒度聚合数据。"""
        def _get_key(row: dict) -> str:
            val = str(row.get(time_col, ""))
            dt = self._parse_date(val)
            if dt is None:
                return val
            if level == "week":
                iso = dt.isocalendar()
                return f"{iso[0]}-W{iso[1]:02d}"
            elif level == "month":
                return dt.strftime("%Y-%m")
            else:  # quarter
                q = (dt.month - 1) // 3 + 1
                return f"{dt.year}-Q{q}"

        # 确定分组键
        if scenario == "S3":
            dim_col = scenario_info["dimension_col"]
        metric_cols = scenario_info.get("selected_metrics", scenario_info.get("metric_cols", []))

        grouped: dict[str, dict] = {}
        for row in data:
            key = _get_key(row)
            if key not in grouped:
                grouped[key] = {time_col: key}
                if scenario == "S3":
                    grouped[key][dim_col] = str(row.get(dim_col, ""))
                for mc in metric_cols:
                    grouped[key][mc] = 0
            for mc in metric_cols:
                grouped[key][mc] = grouped[key].get(mc, 0) + self._to_number(row.get(mc))

        result = list(grouped.values())
        # 按时间排序
        result = self._sort_by_time(result, time_col)
        logger.info("LineChartAnalyzer: %s聚合 %d → %d 条", level, len(data), len(result))
        return result

    def _sample_data(self, data: list[dict]) -> list[dict]:
        """等间隔采样至200点（§9.3）。"""
        n = len(data)
        interval = n // 200
        if interval <= 1:
            return data[:200]
        return [data[i] for i in range(0, n, interval)][:200]

    def _build_raw_series(
        self,
        scenario: str,
        scenario_info: dict,
        data: list[dict],
    ) -> dict:
        """按场景构建序列数据。

        S1: {"指标名": [数值列表]}
        S2: {"指标名1": [数值列表], "指标名2": [...]}
        S3: {"维度值1": [数值列表], "维度值2": [...]}
        """
        if scenario == "S3":
            dim_col = scenario_info["dimension_col"]
            metric = scenario_info["selected_metrics"][0]
            series: dict[str, list] = {}
            for dv in scenario_info["dimension_values"]:
                series[dv] = []
            for row in data:
                dv = str(row.get(dim_col, ""))
                if dv in series:
                    series[dv].append(self._to_number(row.get(metric)))
            return series
        else:
            metrics = scenario_info.get("selected_metrics", scenario_info.get("metric_cols", []))
            series: dict[str, list] = {}
            for mc in metrics:
                series[mc] = []
            for row in data:
                for mc in metrics:
                    series[mc].append(self._to_number(row.get(mc)))
            return series

    # ================================================================
    # Step 4: ECharts Option 生成（§4, §7, §8）
    # ================================================================

    def _build_echarts_option(
        self,
        scenario: str,
        scenario_info: dict,
        processed: dict,
    ) -> dict:
        """生成 ECharts option。"""
        series_data = processed["series_data"]
        node_count = processed["node_count"]
        x_data = processed["x_data"]
        time_col = scenario_info["time_col"]

        # 构建 series
        series = self._build_series_list(scenario, scenario_info, series_data, processed)

        # 判断双Y轴（§7.2）
        use_dual_axis = False
        if scenario == "S2" and len(series) >= 2:
            use_dual_axis = self._should_use_dual_axis(series)

        # X轴标签（§4.2）
        x_label: dict = {}
        if node_count <= 10:
            x_label = {"interval": 0}
        elif node_count <= 20:
            x_label = {"interval": 1, "rotate": 45}
        else:
            x_label = {"interval": 2, "rotate": 45}
            # 精简时间格式
            x_data = self._simplify_time_labels(x_data)

        # 标题（§8.4）
        title = self._generate_title(scenario, scenario_info)

        # 构建 option
        option: dict[str, Any] = {
            "title": {"text": title, "left": "center", "textStyle": {"fontSize": 16}},
            "tooltip": {
                "trigger": "axis",
                "formatter": self._build_tooltip_formatter(scenario, scenario_info),
            },
            "legend": {
                "type": "scroll" if len(series) > 5 else "plain",
                "top": 35,
                "textStyle": {"fontSize": 12},
            },
            "grid": {
                "left": 60,
                "right": 80 if use_dual_axis else 40,
                "bottom": 60 if node_count > self.DATAZOOM_THRESHOLD else 40,
                "top": 80,
            },
            "xAxis": {
                "type": "category",
                "data": x_data,
                "name": time_col,
                "axisLabel": x_label,
                "boundaryGap": False,
            },
            "yAxis": self._build_y_axis(scenario, series, use_dual_axis),
            "series": series,
            "color": self.LINE_COLORS,
        }

        # dataZoom（§9.2）
        if node_count > self.DATAZOOM_THRESHOLD:
            option["dataZoom"] = [{
                "type": "slider",
                "show": True,
                "start": 0,
                "end": min(100, int(200 / node_count * 100)) if node_count > 200 else 100,
                "height": 20,
                "bottom": 8,
            }]

        return option

    def _build_series_list(
        self,
        scenario: str,
        scenario_info: dict,
        series_data: dict[str, list],
        processed: dict,
    ) -> list[dict]:
        """构建 ECharts series 列表（§8.2 样式规范）。"""
        node_count = processed["node_count"]
        series_list: list[dict] = []
        colors = self.LINE_COLORS

        for i, (name, values) in enumerate(series_data.items()):
            color = colors[i % len(colors)]
            s: dict[str, Any] = {
                "name": name,
                "type": "line",
                "data": values,
                "lineStyle": {"width": self.LINE_WIDTH, "color": color},
                "itemStyle": {"color": color},
                "symbol": "circle",
                "symbolSize": self.MARKER_SIZE,
                "emphasis": {"focus": "series"},
            }

            # 平滑曲线（§8.2）：≥10数据点
            if node_count >= self.SMOOTH_THRESHOLD:
                s["smooth"] = True

            # 双Y轴分配（§7.2）
            if scenario == "S2" and self._should_use_dual_axis(series_list + [s]):
                pass  # yAxisIndex 在 _build_y_axis 中处理

            series_list.append(s)

        return series_list

    def _should_use_dual_axis(self, series: list[dict]) -> bool:
        """判断是否应启用双Y轴（§7.2）。"""
        if len(series) < 2:
            return False
        ranges: list[float] = []
        for s in series:
            data = s.get("data", [])
            if not data:
                continue
            vals = [v for v in data if v is not None]
            if not vals:
                continue
            ranges.append(max(vals) - min(vals))
        if len(ranges) < 2:
            return False
        return max(ranges) / (min(ranges) + 0.001) >= self.DUAL_AXIS_RATIO

    def _build_y_axis(
        self,
        scenario: str,
        series: list[dict],
        use_dual_axis: bool,
    ) -> list[dict]:
        """构建 Y 轴配置（§7）。"""
        if scenario == "S3" or not use_dual_axis:
            return [{
                "type": "value",
                "name": "数值",
                "nameTextStyle": {"fontSize": 12},
                "splitLine": {"lineStyle": {"type": "dashed"}},
            }]

        # 双Y轴（§7.2）
        # 按数值范围分配：范围最大→左轴，其余→右轴
        sorted_series = sorted(
            enumerate(series),
            key=lambda x: (
                max((v for v in x[1].get("data", []) if v is not None), default=0)
                - min((v for v in x[1].get("data", []) if v is not None), default=0)
            ),
            reverse=True,
        )
        left_idx = sorted_series[0][0] if sorted_series else 0

        # 为 series 设置 yAxisIndex
        for i, s in enumerate(series):
            s["yAxisIndex"] = 0 if i == left_idx else 1

        return [
            {
                "type": "value",
                "name": series[left_idx]["name"] if left_idx < len(series) else "数值",
                "nameTextStyle": {"fontSize": 12},
                "splitLine": {"lineStyle": {"type": "solid"}},
            },
            {
                "type": "value",
                "name": "次轴",
                "nameTextStyle": {"fontSize": 12},
                "splitLine": {"show": False},
            },
        ]

    def _simplify_time_labels(self, labels: list[str]) -> list[str]:
        """精简时间标签（§4.2 精简格式）。"""
        result: list[str] = []
        for label in labels:
            s = str(label)
            if "-Q" in s or "Q" in s:
                result.append(s)
            elif s.count("-") == 2 or "/" in s:
                # YYYY-MM-DD → MM-DD
                parts = s.replace("/", "-").split("-")
                if len(parts) >= 2:
                    result.append(f"{parts[1]}-{parts[2]}" if len(parts) >= 3 else f"{parts[0]}-{parts[1]}")
                else:
                    result.append(s)
            else:
                result.append(s)
        return result

    def _generate_title(self, scenario: str, scenario_info: dict) -> str:
        """自动生成图表标题（§8.4）。"""
        time_col = scenario_info["time_col"]
        if scenario == "S1":
            metric = scenario_info["selected_metrics"][0]
            return f"{time_col}{metric}趋势"
        elif scenario == "S2":
            return f"{time_col}多指标对比"
        else:  # S3
            metric = scenario_info["selected_metrics"][0]
            dim_col = scenario_info.get("dimension_col", "")
            return f"{metric}按{dim_col}对比"

    def _build_tooltip_formatter(self, scenario: str, scenario_info: dict) -> str:
        """构建 tooltip formatter（§8.5）。"""
        # 返回 JS formatter 字符串（ECharts 会在前端执行）
        return (
            "function(params) {"
            "  var result = params[0].axisValue + '<br/>';"
            "  params.forEach(function(p) {"
            "    result += p.marker + ' ' + p.seriesName + ': ' + "
            "      (p.value != null ? parseFloat(p.value).toFixed(2) : '-') + '<br/>';"
            "  });"
            "  return result;"
            "}"
        )

    # ================================================================
    # Step 5: 元数据构建（§10, §12）
    # ================================================================

    def _build_meta(
        self,
        scenario: str,
        scenario_info: dict,
        processed: dict,
    ) -> LineChartMeta:
        """构建折线图控制元数据。"""
        return LineChartMeta(
            scenario=scenario,
            time_col=scenario_info["time_col"],
            dimension_col=scenario_info.get("dimension_col"),
            metric_cols=scenario_info.get("metric_cols", []),
            dimension_values=scenario_info.get("dimension_values", []),
            metric_labels=scenario_info.get("metric_labels", {}),
            default_dimensions=scenario_info.get("default_dimensions", []),
            default_metrics=scenario_info.get("selected_metrics", []),
            total_data_points=len(self.data),
            was_aggregated=processed.get("was_aggregated", False),
            aggregation_level=processed.get("aggregation_level"),
            raw_data=processed.get("raw_data", self.data),
        )

    # ================================================================
    # 工具方法
    # ================================================================

    @staticmethod
    def _to_number(value: Any) -> float:
        """安全转换值为数字。"""
        if value is None:
            return 0
        if isinstance(value, (int, float)):
            return float(value)
        try:
            return float(value)
        except (ValueError, TypeError):
            return 0

    @staticmethod
    def _parse_date(s: str) -> datetime | None:
        """尝试解析日期字符串。"""
        s = str(s).strip()
        for fmt in ["%Y-%m-%d", "%Y/%m/%d", "%Y-%m", "%Y/%m", "%Y", "%Y-%m-%d %H:%M:%S"]:
            try:
                return datetime.strptime(s[:len(fmt)], fmt)
            except (ValueError, IndexError):
                continue
        return None


# ============================================================
# ChartService — 业务编排 v2
# ============================================================

class ChartService:
    """图表分析服务 v2。

    编排流程：取 SQL → 校验 hash → 安全校验 → 执行 SQL → 规则分析。
    支持用户配置传参。
    """

    async def analyze(
        self, task_id: str, chart_config: ChartConfig | None = None
    ) -> dict:
        """执行图表分析。

        参数：
            task_id: 查询任务 ID
            chart_config: 用户自定义图表配置（可选）

        返回：
            {
                "analyzable": bool,
                "reason": "..."|null,
                "fields": FieldInfo|null,
                "config": ChartConfig|null,
                "charts": {...},
                "query_text": "用户原始问题"|null,
            }

        异常：
            ChartAnalysisError: 数据获取或分析失败
        """
        # 1. 从 chat_message 取 SQL + 同 session 下的 user query_text
        async with mysql_client_manager_meta.session_factory() as meta_session:
            chat_repo = ChatMysqlRepository(meta_session)
            msg = await chat_repo.get_by_task_id(task_id)

        if not msg or not msg.sql_text:
            raise ChartAnalysisError("task_id 不存在或 SQL 为空")

        sql = msg.sql_text

        # 2. 校验 sql_hash
        computed_hash = hashlib.sha256(sql.encode()).hexdigest()
        if computed_hash != msg.sql_hash:
            logger.warning("ChartService task_id={} sql_hash 校验失败", task_id)
            raise ChartAnalysisError("SQL 校验失败，可能被篡改")

        # 3. 安全校验
        violation = check_non_select_statement(sql)
        if violation:
            raise ChartAnalysisError(f"SQL 安全校验失败：{violation.message}")

        # 4. 取同 task_id 对应的 user 消息（query_text）
        user_query_text: str | None = None
        async with mysql_client_manager_meta.session_factory() as meta_session:
            user_repo = ChatMysqlRepository(meta_session)
            user_msg = await user_repo.get_user_query_by_task_id(task_id)
            if user_msg:
                user_query_text = user_msg

        # 5. 执行 SQL 获取分析数据（不做 LIMIT，保留完整聚合结果）
        if mysql_client_manager_dw.session_factory is None:
            mysql_client_manager_dw.init()

        async with mysql_client_manager_dw.session_factory() as dw_session:
            dw_repo = DwMySQLRepository(dw_session)
            try:
                raw_data = await dw_repo.execute_sql(sql)
            except Exception as e:
                raise ChartAnalysisError(f"SQL 执行失败：{e}")

        if not raw_data:
            return {
                "analyzable": False,
                "reason": "查询结果为空",
                "fields": None,
                "config": None,
                "charts": {},
                "query_text": user_query_text,
            }

        # 6. 规则引擎分析（传入用户配置）
        analyzer = ChartAnalyzer(raw_data)
        result = analyzer.analyze(user_config=chart_config)
        result["query_text"] = user_query_text
        return result
