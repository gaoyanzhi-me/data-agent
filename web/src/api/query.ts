import type { ApiResult, PageResult } from '@/types/api'
import { get } from './index'

/** 分页查询 */
export function queryPage(taskId: string, page = 1, pageSize = 20) {
  return get<ApiResult<PageResult>>('/talk/query/page', { task_id: taskId, page, page_size: pageSize })
}
