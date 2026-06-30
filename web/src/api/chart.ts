import type { ApiResult, ChartData } from '@/types/api'
import { post } from './index'

/** 图表分析 */
export function analyzeChart(taskId: string) {
  return post<ApiResult<ChartData>>('/chart/analyze', { task_id: taskId })
}
