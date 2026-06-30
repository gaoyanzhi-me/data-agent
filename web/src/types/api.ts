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
  charts: Record<string, any>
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
