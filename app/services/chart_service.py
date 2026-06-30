"""ChartService — 图表分析服务。

不依赖 LLM，使用纯规则引擎：
1. 列类型推断（NUMERIC / TIME / CATEGORY / TEXT）
2. 图表类型判定（bar / line / pie）
3. ECharts option 格式数据生成

依赖：
- ChatMysqlRepository（从 meta 库取 SQL）
- DwMySQLRepository（执行 SQL 获取分析数据）
"""

from __future__ import annotations

import hashlib
from enum import Enum
from typing import Any

from app.clients.mysql_client_manager import mysql_client_manager_dw, mysql_client_manager_meta
from app.core.log import logger
from app.repositories.mysql.chat_mysql_repository import ChatMysqlRepository
from app.repositories.mysql.dw_mysql_repository import DwMySQLRepository
from skills.nl2sql.scripts.sql_rules import check_non_select_statement


class ChartAnalysisError(Exception):
    """图表分析异常。"""
    pass


class ColumnType(Enum):
    NUMERIC = "numeric"    # 全是 int/float
    TIME = "time"          # 列名含 date/time/月/年/周，或值匹配日期格式
    CATEGORY = "category"  # 非数值、非时间、唯一值数 2-50
    TEXT = "text"          # 唯一值太多或纯文本（不适合做轴）


# ============================================================
# ChartAnalyzer — 规则引擎
# ============================================================

class ChartAnalyzer:
    """图表分析规则引擎。

    输入：row data（list[dict]）
    输出：{"analyzable": bool, "charts": {...}}
    """

    def __init__(self, data: list[dict]):
        if not data:
            raise ChartAnalysisError("数据为空，无法分析")
        self.data = data
        self.columns = list(data[0].keys())
        self.column_types: dict[str, ColumnType] = {}

    def analyze(self) -> dict:
        """执行完整分析流程。

        返回：
            {"analyzable": true/false, "reason": "...", "charts": {bar: {...}, pie: {...}}}
        """
        # Step 1: 列类型推断
        self.column_types = self._infer_column_types()

        # Step 2: 图表判定
        charts = self._determine_charts()
        if not charts:
            return {
                "analyzable": False,
                "reason": self._unanalyzable_reason(),
                "charts": {},
            }

        # Step 3: 生成 ECharts 数据
        result_charts: dict[str, dict] = {}
        for chart_type, config in charts.items():
            echarts_data = self._generate_echarts_data(chart_type, config)
            if echarts_data:
                result_charts[chart_type] = echarts_data

        if not result_charts:
            return {
                "analyzable": False,
                "reason": "数据不满足图表展示条件",
                "charts": {},
            }

        return {"analyzable": True, "reason": None, "charts": result_charts}

    # ---- 列类型推断 ----

    def _infer_column_types(self) -> dict[str, ColumnType]:
        """推断每列的数据类型。

        遍历所有行的值，判定每个列的类型。
        """
        types: dict[str, ColumnType] = {}
        for col in self.columns:
            types[col] = self._infer_single_column(col)
        return types

    def _infer_single_column(self, col: str) -> ColumnType:
        """推断单列的类型。

        判定优先级：TIME > NUMERIC > CATEGORY / TEXT
        """
        values = [row.get(col) for row in self.data]

        # 检查是否为 TIME 列（列名或值匹配）
        if self._is_time_column(col, values):
            return ColumnType.TIME

        # 检查是否为 NUMERIC 列
        if self._is_numeric_column(values):
            return ColumnType.NUMERIC

        # 统计唯一值数
        unique_values = set(str(v) for v in values if v is not None)
        unique_count = len(unique_values)
        total_count = len(values)

        # 非数值 + 唯一值 2-50 → CATEGORY
        # 注：不再要求 unique_count <= total_count * 0.8
        # 原因：GROUP BY 聚合结果的维度列必然 100% 唯一，
        #       80% 阈值会把所有聚合维度误判为 TEXT
        if 2 <= unique_count <= 50:
            return ColumnType.CATEGORY

        # 其余 → TEXT
        return ColumnType.TEXT

    def _is_time_column(self, col_name: str, values: list) -> bool:
        """检查是否为时间列。

        判定规则：
        1. 列名含 date/time/月/年/周/日期/时间
        2. 值匹配 YYYY-MM-DD / YYYY-MM / YYYY-MM-DD HH:MM:SS 格式
        """
        time_keywords = ("date", "time", "月", "年", "周", "日期", "时间")
        col_lower = col_name.lower()
        if any(kw in col_lower for kw in time_keywords):
            return True

        # 值匹配日期格式
        import re
        date_pattern = re.compile(r'^\d{4}[-/]\d{1,2}([-/]\d{1,2})?')
        time_pattern = re.compile(r'^\d{4}[-/]\d{1,2}[-/]\d{1,2}\s+\d{1,2}:\d{1,2}')
        match_count = 0
        for v in values:
            if v is None:
                continue
            s = str(v)
            if time_pattern.match(s) or date_pattern.match(s):
                match_count += 1
        # 超过一半的值匹配日期格式 → TIME 列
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

    # ---- 图表判定 ----

    def _determine_charts(self) -> dict[str, dict]:
        """根据列类型判定可生成的图表。

        返回：
            {图表类型: {配置信息}}
        """
        charts: dict[str, dict] = {}
        row_count = len(self.data)

        num_cols = [c for c, t in self.column_types.items() if t == ColumnType.NUMERIC]
        cat_cols = [c for c, t in self.column_types.items() if t == ColumnType.CATEGORY]
        time_cols = [c for c, t in self.column_types.items() if t == ColumnType.TIME]

        # 柱形图：≥1 CATEGORY + ≥1 NUMERIC，行数 2-50
        if cat_cols and num_cols and 2 <= row_count <= 50:
            category_col = cat_cols[0]
            category_values = list(dict.fromkeys(
                str(row.get(category_col)) for row in self.data
            ))
            if 2 <= len(category_values) <= 20:
                charts["bar"] = {
                    "category_field": category_col,
                    "value_fields": num_cols[:3],  # 最多 3 个数值字段
                }

        # 折线图：有 TIME + ≥1 NUMERIC，行数 ≥3
        if time_cols and num_cols and row_count >= 3:
            charts["line"] = {
                "time_field": time_cols[0],
                "value_fields": num_cols[:3],
            }

        # 饼图：1 CATEGORY + 1 NUMERIC，类别数 2-10
        if cat_cols and num_cols:
            category_col = cat_cols[0]
            category_values = list(dict.fromkeys(
                str(row.get(category_col)) for row in self.data
            ))
            if 2 <= len(category_values) <= 10:
                charts["pie"] = {
                    "category_field": category_col,
                    "value_field": num_cols[0],
                }

        return charts

    def _unanalyzable_reason(self) -> str:
        """生成不可图表化的原因说明。"""
        row_count = len(self.data)
        num_cols = [c for c, t in self.column_types.items() if t == ColumnType.NUMERIC]
        cat_cols = [c for c, t in self.column_types.items() if t == ColumnType.CATEGORY]
        time_cols = [c for c, t in self.column_types.items() if t == ColumnType.TIME]

        if row_count == 1:
            return "查询结果为单值聚合，无可比较维度，不推荐图表展示"
        if not num_cols:
            return "查询结果中无数值列，无法生成图表"
        if not cat_cols and not time_cols:
            return "查询结果中无类别列或时间列，无法确定图表维度"
        if row_count > 50:
            return f"查询结果行数过多（{row_count} 行），超出图表展示上限（50 行）"
        return "数据不满足图表展示条件"

    # ---- ECharts 数据生成 ----

    def _generate_echarts_data(self, chart_type: str, config: dict) -> dict | None:
        """根据图表类型和配置生成 ECharts option 数据。"""
        if chart_type == "bar":
            return self._generate_bar_echarts(config)
        elif chart_type == "line":
            return self._generate_line_echarts(config)
        elif chart_type == "pie":
            return self._generate_pie_echarts(config)
        return None

    def _generate_bar_echarts(self, config: dict) -> dict:
        """生成柱形图 ECharts option。"""
        category_field = config["category_field"]
        value_fields = config["value_fields"]

        x_data = [str(row.get(category_field)) for row in self.data]
        series = []
        for vf in value_fields:
            series.append({
                "name": vf,
                "type": "bar",
                "barMaxWidth": 40,
                "label": {
                    "show": True,
                    "position": "top",
                    "formatter": "{c}",
                    "fontSize": 14,
                    "color": "#606266",
                },
                "data": [self._to_number(row.get(vf)) for row in self.data],
            })

        return {
            "label": "柱形图",
            "x_field": category_field,
            "y_fields": value_fields,
            "data": {
                "title": {"text": "柱形图", "left": "center"},
                "tooltip": {"trigger": "axis"},
                "legend": {"type": "scroll", "top": 30},
                "grid": {"left": 70, "right": 50, "bottom": 60, "top": 80},
                "xAxis": {
                    "type": "category", "data": x_data,
                    "name": category_field,
                    "axisLabel": {"interval": 0},
                },
                "yAxis": {"type": "value", "name": "数值"},
                "series": series,
            },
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

        return {
            "label": "折线图",
            "x_field": time_field,
            "y_fields": value_fields,
            "data": {
                "title": {"text": "折线图", "left": "center"},
                "tooltip": {"trigger": "axis"},
                "legend": {"type": "scroll", "top": 30},
                "grid": {"left": 60, "right": 30, "bottom": 60, "top": 70},
                "xAxis": {"type": "category", "data": x_data, "name": time_field},
                "yAxis": {"type": "value", "name": "数值"},
                "series": series,
            },
        }

    def _generate_pie_echarts(self, config: dict) -> dict:
        """生成饼图 ECharts option。"""
        category_field = config["category_field"]
        value_field = config["value_field"]

        pie_data = [
            {"name": str(row.get(category_field)), "value": self._to_number(row.get(value_field))}
            for row in self.data
        ]
        total_value = sum(d["value"] for d in pie_data)

        return {
            "label": "饼图",
            "category_field": category_field,
            "value_field": value_field,
            "data": {
                "title": {"text": "饼图", "left": "center"},
                "tooltip": {"trigger": "item", "formatter": "{b}: {c} ({d}%)"},
                "legend": {"type": "scroll", "orient": "vertical", "left": "left", "top": "middle"},
                "graphic": [
                    {
                        "type": "text",
                        "left": 8,
                        "bottom": 12,
                        "style": {
                            "text": f"合计：{total_value:,}",
                            "textAlign": "left",
                            "fill": "#303133",
                            "fontSize": 14,
                            "fontWeight": "bold",
                        },
                    }
                ],
                "series": [
                    {
                        "name": value_field,
                        "type": "pie",
                        "radius": ["30%", "60%"],
                        "center": ["55%", "52%"],
                        "data": pie_data,
                        "label": {
                            "formatter": "{b}: {d}%",
                            "fontSize": 12,
                        },
                    }
                ],
            },
        }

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
# ChartService — 业务编排
# ============================================================

class ChartService:
    """图表分析服务。

    编排流程：取 SQL → 校验 hash → 安全校验 → 执行 SQL → 规则分析。
    """

    async def analyze(self, task_id: str) -> dict:
        """执行图表分析。

        参数：
            task_id: 查询任务 ID

        返回：
            {
                "analyzable": bool,
                "reason": "..."|null,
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
                "charts": {},
                "query_text": user_query_text,
            }

        # 6. 规则引擎分析
        analyzer = ChartAnalyzer(raw_data)
        result = analyzer.analyze()
        result["query_text"] = user_query_text
        return result
