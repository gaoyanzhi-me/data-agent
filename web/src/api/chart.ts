import type { ApiResult, ChartData, ChartRequest } from '@/types/api'
import { post } from './index'

/**
 * 图表分析（v2）
 *
 * @param request 请求参数 { task_id, chart_config? }
 *   - chart_config 可选，不传则后端自动推断最佳配置
 *   - 传 chart_config 则按用户自定义配置生成图表
 */
export function analyzeChart(request: ChartRequest) {
  return post<ApiResult<ChartData>>('/chart/analyze', request)
}
