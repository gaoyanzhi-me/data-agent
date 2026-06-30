import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { SessionListItem, SessionDetail, QuerySSEResult } from '@/types/api'
import { getSessionList, getSessionDetail, deleteTask, deleteSession } from '@/api/history'

export const useChatStore = defineStore('chat', () => {
  // ---- 会话列表 ----
  const sessions = ref<SessionListItem[]>([])
  const sessionsTotal = ref(0)
  const sessionsLoading = ref(false)

  async function fetchSessions(page = 1, pageSize = 20) {
    sessionsLoading.value = true
    try {
      const res = await getSessionList(page, pageSize)
      sessions.value = res.data.items
      sessionsTotal.value = res.data.total
    } finally {
      sessionsLoading.value = false
    }
  }

  // ---- 当前会话 ----
  const currentSessionId = ref<string>('')
  const currentSession = ref<SessionDetail | null>(null)

  async function fetchSessionDetail(sessionId: string) {
    const res = await getSessionDetail(sessionId)
    currentSession.value = res.data
    currentSessionId.value = sessionId
  }

  // ---- 查询结果 ----
  const lastQueryResult = ref<QuerySSEResult | null>(null)
  const queryLoading = ref(false)

  function setQueryResult(result: QuerySSEResult) {
    lastQueryResult.value = result
  }

  // ---- 操作 ----
  async function removeTask(taskId: string) {
    await deleteTask(taskId)
  }

  async function removeSession(sessionId: string) {
    await deleteSession(sessionId)
    if (currentSessionId.value === sessionId) {
      currentSessionId.value = ''
      currentSession.value = null
    }
    await fetchSessions()
  }

  return {
    sessions,
    sessionsTotal,
    sessionsLoading,
    currentSessionId,
    currentSession,
    lastQueryResult,
    queryLoading,
    fetchSessions,
    fetchSessionDetail,
    setQueryResult,
    removeTask,
    removeSession,
  }
})
