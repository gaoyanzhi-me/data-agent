import type { ApiResult, PageResult, ApprovalRequest } from '@/types/api'
import { get, post } from './index'

/** 分页查询 */
export function queryPage(taskId: string, page = 1, pageSize = 20) {
  return get<ApiResult<PageResult>>('/talk/query/page', { task_id: taskId, page, page_size: pageSize })
}

/** 人在回路审批 — 提交审批决策 */
export function approveExecution(data: ApprovalRequest) {
  return post<ApiResult<{ action: string; approval_id: string }>>('/talk/query/approve', data)
}
