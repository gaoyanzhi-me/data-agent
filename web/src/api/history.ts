import type { ApiResult, SessionDetail, SessionListItem, PageResult } from '@/types/api'
import { get, post } from './index'

/** 获取会话列表（分页） */
export function getSessionList(page = 1, pageSize = 20) {
  return get<ApiResult<PageResult<SessionListItem>>>('/history/sessions_page', { page, page_size: pageSize })
}

/** 获取会话详情 */
export function getSessionDetail(sessionId: string) {
  return get<ApiResult<SessionDetail>>(`/history/session_info/${sessionId}`)
}

/** 删除单轮对话 */
export function deleteTask(taskId: string) {
  return post<ApiResult<{ status: string; deleted_count: number; session_cleaned: boolean }>>(
    `/history/delete_task/${taskId}`
  )
}

/** 删除整个会话 */
export function deleteSession(sessionId: string) {
  return post<ApiResult<{ status: string; deleted_message_count: number }>>(
    `/history/delete_session/${sessionId}`
  )
}
