/** API 统一响应类型 */

export interface ApiResult<T = any> {
  code: number
  status: string
  message: string
  data: T
}

export interface PageResult<T = any> {
  total: number
  page: number
  page_size: number
  total_pages: number
  items: T[]
}

/** 会话列表项 */
export interface SessionListItem {
  session_id: string
  title: string
  message_count: number
  create_time: number  // Unix 时间戳（秒）
}

/** 会话详情 */
export interface SessionDetail {
  session_id: string
  title: string
  create_time: number  // Unix 时间戳（秒）
  tasks: TaskDetailItem[]
}

export interface TaskDetailItem {
  task_id: string
  role: 'user' | 'assistant'
  query_text: string
  error: string | null
  row_count: number | null
  create_time: number  // Unix 时间戳（秒）
}

// ============================================================
// 图表分析 v2 — 字段元数据 & 配置
// ============================================================

/** 单个字段的元数据（对应后端 FieldMeta） */
export interface FieldMeta {
  /** 字段名（列名） */
  name: string
  /** 字段类型：'time' | 'category' | 'numeric' */
  type: 'time' | 'category' | 'numeric'
  /** 采样值（分类字段返回所有唯一值，时间/数值返回前5个示例） */
  sample_values: string[]
  /** 数值字段的单位（如'万'、'元'、'个'） */
  unit?: string | null
}

/** 字段分类信息（三组，对应后端 FieldInfo） */
export interface FieldInfo {
  /** 📅 时间字段（可作X轴主维度） */
  time_fields: FieldMeta[]
  /** 🏷️ 分类字段（可作筛选条件） */
  category_fields: FieldMeta[]
  /** 📊 数值字段（可作Y轴指标） */
  numeric_fields: FieldMeta[]
}

/** 分类筛选配置（对应后端 CategoryFilter） */
export interface CategoryFilter {
  /** 分类字段名（如'区域'） */
  field: string
  /** 筛选的具体值（如'华北'） */
  value: string
}

/** 用户图表配置（对应后端 ChartConfig） */
export interface ChartConfig {
  /** X轴主维度字段名 */
  x_axis: string
  /** 分类筛选条件（可选，最多1个） */
  category_filter: CategoryFilter | null
  /** Y轴数值指标字段名列表（1~2个） */
  y_axes: string[]
}

/** 图表分析请求体（v2，对应后端 ChartRequest） */
export interface ChartRequest {
  /** 查询任务 ID */
  task_id: string
  /** 用户自定义图表配置（可选） */
  chart_config?: ChartConfig | null
}

// ============================================================
// 折线图 v2 — 控制元数据（折线图设计规则 §12）
// ============================================================

/** 折线图控制元数据（后端 LineChartMeta，供前端 LineChartPanel 使用） */
export interface LineMeta {
  /** 判别字段，固定为 'line' */
  type: 'line'
  /** 场景编号：'S1' | 'S2' | 'S3' */
  scenario: 'S1' | 'S2' | 'S3'
  /** 时间轴字段名 */
  time_col: string
  /** 维度字段名（仅 S3） */
  dimension_col?: string | null
  /** 数值指标字段名列表 */
  metric_cols: string[]
  /** 维度值列表（仅 S3，按数值总和降序排列） */
  dimension_values: string[]
  /** 指标列名 → 显示标签映射 */
  metric_labels: Record<string, string>
  /** 默认选中的维度值（S3） */
  default_dimensions: string[]
  /** 默认选中的指标列名（S2） */
  default_metrics: string[]
  /** 原始数据点总数 */
  total_data_points: number
  /** 是否执行了时间聚合 */
  was_aggregated: boolean
  /** 聚合粒度 */
  aggregation_level?: string | null
  /** 全量原始数据（供前端本地过滤，§10.2） */
  raw_data: Record<string, any>[]
}

/** 单个图表配置（后端 _generate_*_echarts 输出） */
export interface ChartOption {
  /** 中文图名（柱形图 / 折线图 / 饼图） */
  label: string
  /** 真实 ECharts option，可直接传给 setOption */
  data: Record<string, any>
  /** X轴字段名 */
  x_field?: string
  /** Y轴字段名列表 */
  y_fields?: string[]
  /** 饼图控制元数据（饼图 v2，见饼图设计规则 §8） */
  meta?: PieMeta | LineMeta
  /** 其它后端附加字段 */
  [key: string]: any
}

// ============================================================
// 饼图 v2 — 控制元数据（饼图设计规则 §4, §8）
// ============================================================

/** 饼图数据项 */
export interface PieDataItem {
  name: string
  value: number
}

/** 饼图控制元数据（后端返回，供前端控制面板使用） */
export interface PieMeta {
  /** 判别字段，固定为 'pie' */
  type: 'pie'
  /** 饼图模式 */
  mode: 'time_series_pie' | 'value_selector_pie' | 'single_pie'
  /** 时间字段名（time_series_pie 模式） */
  time_col?: string
  /** 分类字段名 */
  category_col?: string
  /** 数值字段名（single_pie / time_series_pie 模式） */
  value_col?: string
  /** 数值字段名列表（value_selector_pie 模式） */
  value_cols?: string[]
  /** 时间点列表（time_series_pie 模式） */
  time_values?: string[]
  /** 默认展示时间点（time_series_pie 模式） */
  default_time?: string
  /** 默认展示数值维度（value_selector_pie 模式） */
  default_col?: string
  /** 各时间点的饼图数据（time_series_pie 模式） */
  time_data?: Record<string, PieDataItem[]>
  /** 各数值维度的饼图数据（value_selector_pie 模式） */
  value_data?: Record<string, PieDataItem[]>
  /** 饼图数据（single_pie 模式） */
  data?: PieDataItem[]
}

/** 图表分析响应（v2，对应后端 ChartResponse） */
export interface ChartData {
  analyzable: boolean
  reason?: string
  /** 字段分类元数据（可图表化时返回，供前端配置面板使用） */
  fields?: FieldInfo | null
  /** 当前生效的图表配置 */
  config?: ChartConfig | null
  charts: Record<string, ChartOption>
  query_text?: string
}

/** 查询 SSE 结果 */
export interface QuerySSEResult {
  session_id: string
  task_id: string
  result_json: any[]
  page_info: {
    total: number
    page: number
    page_size: number
    total_pages: number
    has_next: boolean
  }
}

// ============================================================
// 人在回路审批
// ============================================================

/** SSE approval_required 事件载荷 */
export interface ApprovalRequired {
  approval_id: string
  sql: string
  message: string
}

/** 审批请求体（POST /api/talk/query/approve） */
export interface ApprovalRequest {
  approval_id: string
  approved: boolean
  reason?: string
}
