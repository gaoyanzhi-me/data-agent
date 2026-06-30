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

/** 图表分析 */
export interface ChartData {
  analyzable: boolean
  reason?: string
  charts: Record<string, ChartOption>
  query_text?: string
}

/** 单个图表配置（后端 _generate_*_echarts 输出） */
export interface ChartOption {
  /** 中文图名（柱形图 / 折线图 / 饼图） */
  label: string
  /** 真实 ECharts option，可直接传给 setOption */
  data: Record<string, any>
  /** 其它后端附加字段（如 x_field、y_fields、category_field、value_field） */
  [key: string]: any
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
