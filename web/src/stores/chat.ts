import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { SessionListItem, SessionDetail, QuerySSEResult, PageResult } from '@/types/api'
import { getSessionList, getSessionDetail, deleteTask, deleteSession } from '@/api/history'

export const useChatStore = defineStore('chat', () => {
  // ---- 会话列表 ----
  const sessions = ref<SessionListItem[]>([])
  const sessionsTotal = ref(0)
  const sessionsLoading = ref(false)

  const sessionsPage = ref(1)
  const sessionsHasMore = ref(true)

  async function fetchSessions(page = 1, pageSize = 20) {
    sessionsLoading.value = true
    try {
      const res = await getSessionList(page, pageSize)
      sessions.value = res.data.items
      sessionsTotal.value = res.data.total
      sessionsPage.value = page
      sessionsHasMore.value = page < res.data.total_pages
    } finally {
      sessionsLoading.value = false
    }
  }

  async function fetchMoreSessions(pageSize = 20) {
    const nextPage = sessionsPage.value + 1
    sessionsLoading.value = true
    try {
      const res = await getSessionList(nextPage, pageSize)
      sessions.value.push(...res.data.items)
      sessionsTotal.value = res.data.total
      sessionsPage.value = nextPage
      sessionsHasMore.value = nextPage < res.data.total_pages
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
  function clearCurrentSession() {
    currentSessionId.value = ''
    currentSession.value = null
    lastQueryResult.value = null
  }

  async function removeTask(taskId: string) {
    await deleteTask(taskId)
  }

  async function removeSession(sessionId: string) {
    await deleteSession(sessionId)
    if (currentSessionId.value === sessionId) {
      clearCurrentSession()
    }
    // 从本地 sessions 中移除
    sessions.value = sessions.value.filter((s) => s.session_id !== sessionId)
  }

  return {
    sessions,
    sessionsTotal,
    sessionsLoading,
    sessionsPage,
    sessionsHasMore,
    currentSessionId,
    currentSession,
    lastQueryResult,
    queryLoading,
    fetchSessions,
    fetchMoreSessions,
    fetchSessionDetail,
    setQueryResult,
    clearCurrentSession,
    removeTask,
    removeSession,
  }
})
