<template>
  <div class="chat-page">
    <!-- 左侧边栏 -->
    <aside class="chat-sidebar">
      <SessionList
        :sessions="store.sessions"
        :current-id="store.currentSessionId"
        :loading="store.sessionsLoading"
        :has-more="store.sessionsHasMore"
        :loading-more="store.sessionsLoading"
        @select="handleSelectSession"
        @delete="handleDeleteSession"
        @new-chat="handleNewChat"
        @load-more="handleLoadMore"
      />
    </aside>

    <!-- 右侧主区域 -->
    <div class="chat-main">
      <div class="chat-messages" ref="messagesRef">
        <!-- 空状态 -->
        <div v-if="messages.length === 0" class="chat-empty">
          <div class="empty-logo">
            <svg viewBox="0 0 1024 1024" width="48" height="48" fill="none" xmlns="http://www.w3.org/2000/svg">
              <rect width="1024" height="1024" rx="220" fill="#EEF2FF"/>
              <path d="M512 240c176.731 0 320 71.634 320 160s-143.269 160-320 160S192 588.366 192 500c0-88.366 143.269-160 320-160z" fill="#4F46E5"/>
              <path d="M192 496v176c0 88.366 143.269 160 320 160s320-71.634 320-160V496" stroke="#4F46E5" stroke-width="52" stroke-linecap="round"/>
              <path d="M192 336v160c0 88.366 143.269 160 320 160s320-71.634 320-160V336" stroke="#6366F1" stroke-width="52" stroke-linecap="round"/>
              <path d="M680 280l128-96v96" stroke="#4F46E5" stroke-width="48" stroke-linecap="round" stroke-linejoin="round"/>
              <path d="M680 184l128 96" stroke="#4F46E5" stroke-width="48" stroke-linecap="round"/>
            </svg>
          </div>
          <h2 class="empty-title">开始与智慧数仓对话</h2>
          <div class="mode-selector">
            <button
              v-for="m in modes"
              :key="m.key"
              :class="['mode-btn', { active: currentMode === m.key }]"
              @click="currentMode = m.key"
            >
              <el-icon :size="14"><component :is="m.icon" /></el-icon>
              {{ m.label }}
            </button>
          </div>
        </div>

        <!-- 消息列表 -->
        <div v-else class="messages-list">
          <ChatMessage
            v-for="(msg, idx) in messages"
            :key="idx"
            :message="msg"
            :total-rounds="totalRounds"
            @page-change="(p) => handlePageChange(msg, p)"
            @chart="openChartPage"
            @delete-task="handleDeleteTask"
          />
        </div>
      </div>

      <!-- 底部输入区 -->
      <div class="chat-input-area">
        <ChatInput
          v-model="queryText"
          :disabled="isStreaming"
          @send="handleSend"
        />
        <p class="chat-footer-text">内容由 AI 生成，请仔细甄别</p>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, onMounted, nextTick, computed, reactive } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useChatStore } from '@/stores/chat'
import { queryPage, approveExecution } from '@/api/query'
import { deleteTask } from '@/api/history'
import SessionList from '@/components/SessionList.vue'
import ChatMessage from '@/components/ChatMessage.vue'
import type { ChatMessageData } from '@/components/ChatMessage.vue'
import ChatInput from '@/components/ChatInput.vue'
import type { QuerySSEResult, TaskDetailItem, ApprovalRequired } from '@/types/api'
import { ChatDotRound, DataLine, MagicStick } from '@element-plus/icons-vue'

const store = useChatStore()

const queryText = ref('')
const isStreaming = ref(false)
const messages = ref<ChatMessageData[]>([])
const messagesRef = ref<HTMLElement>()

const totalRounds = computed(() => messages.value.filter((m) => m.role === 'user').length)

const currentMode = ref('sql')
const modes = [
  { key: 'sql', label: 'SQL 查询', icon: ChatDotRound },
  { key: 'chart', label: '图表分析', icon: DataLine },
  { key: 'insight', label: '智能洞察', icon: MagicStick },
]

onMounted(() => {
  store.fetchSessions()
})

function handleNewChat() {
  messages.value = []
  store.clearCurrentSession()
}

async function handleSelectSession(sessionId: string) {
  try {
    await store.fetchSessionDetail(sessionId)
    if (store.currentSession) {
      // 构建 messages 列表，同时在 assistant 消息上携带 row_count 元信息
      messages.value = store.currentSession.tasks.map((t: TaskDetailItem) => ({
        role: t.role as 'user' | 'assistant',
        content: t.query_text || '',
        error: t.error || undefined,
        taskId: t.task_id,
        _rowCount: t.role === 'assistant' ? (t.row_count ?? 0) : 0,
      }))
      // 并行加载所有有查询结果的 assistant 任务数据（跳过带 error 的，如"用户拒绝执行"）
      const assistantMsgs = messages.value.filter(
        (m) => m.role === 'assistant' && m.taskId && !m.error && (m as any)._rowCount > 0
      )
      await Promise.all(assistantMsgs.map((msg) => loadTaskData(msg.taskId!, msg)))
    }
  } catch (err: any) {
    ElMessage.error('加载会话失败: ' + (err.message || '未知错误'))
  }
}

async function loadTaskData(taskId: string, targetMsg?: ChatMessageData) {
  // 如果消息本身带 error（如用户拒绝执行），不发起请求
  const ai = targetMsg || [...messages.value].reverse().find((m) => m.role === 'assistant')
  if (!ai || ai.error) return
  try {
    const res = await queryPage(taskId, 1, 20)
    const pageData = res.data
    ai.resultData = pageData.items
    if (pageData.items.length > 0) {
      ai.resultColumns = Object.keys(pageData.items[0])
    }
    ai.pageInfo = {
      total: pageData.total,
      page: pageData.page,
      page_size: pageData.page_size,
      total_pages: pageData.total_pages,
    }
  } catch {
    // 静默失败
  }
}

async function handleDeleteSession(sessionId: string) {
  try {
    const isCurrent = store.currentSessionId === sessionId
    await store.removeSession(sessionId)
    ElMessage.success('会话已删除')
    if (isCurrent) {
      handleNewChat()
    }
    await store.fetchSessions()
  } catch (err: any) {
    ElMessage.error('删除失败: ' + (err.message || '未知错误'))
  }
}

async function handleDeleteTask(taskId: string) {
  try {
    await deleteTask(taskId)
    ElMessage.success('已删除当前对话')

    // 刷新当前会话内容
    if (store.currentSessionId) {
      await handleSelectSession(store.currentSessionId)
    }

    // 刷新会话列表
    await store.fetchSessions()
  } catch (err: any) {
    ElMessage.error('删除失败: ' + (err.message || '未知错误'))
  }
}

function handleLoadMore() {
  store.fetchMoreSessions()
}

function scrollToBottom() {
  requestAnimationFrame(() => {
    nextTick(() => {
      if (messagesRef.value) {
        messagesRef.value.scrollTop = messagesRef.value.scrollHeight
      }
    })
  })
}

async function handleSend(text: string) {
  if (!text.trim() || isStreaming.value) return

  messages.value.push({ role: 'user', content: text })
  queryText.value = ''

  const aiMsg = reactive<ChatMessageData>({
    role: 'assistant',
    content: '',
    isStreaming: true,
    stages: [],
  })
  messages.value.push(aiMsg)
  scrollToBottom()

  isStreaming.value = true

  try {
    const response = await fetch('/api/talk/query', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'text/event-stream',
      },
      body: JSON.stringify({
        query: text,
        session_id: store.currentSessionId || undefined,
      }),
    })

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`)
    }

    const reader = response.body?.getReader()
    if (!reader) throw new Error('不支持流式读取')

    const decoder = new TextDecoder()
    let leftover = ''
    let pendingApproval: ApprovalRequired | null = null

    function parseSSELine(line: string) {
      if (!line.startsWith('data: ')) return
      const dataStr = line.slice(6).trim()
      if (!dataStr) return

      try {
        const data = JSON.parse(dataStr)

        if (data.stage) {
          aiMsg.stage = data.stage
          aiMsg.stages = [...(aiMsg.stages || []), data.stage]
        } else if (data.message !== undefined) {
          aiMsg.reasoning = (aiMsg.reasoning || '') + data.message
        } else if (data.approval_required) {
          // 人在回路：设置待审批标记，由外层 while 循环异步处理
          pendingApproval = data.approval_required as ApprovalRequired
          aiMsg.stage = '等待用户确认 SQL 执行...'
          aiMsg.stages = [...(aiMsg.stages || []), '等待用户确认 SQL 执行...']
        } else if (data.result) {
          const result: QuerySSEResult = data.result
          store.setQueryResult(result)
          if (result.session_id && !store.currentSessionId) {
            store.currentSessionId = result.session_id
            store.fetchSessions()
          }
          aiMsg.stage = undefined
          aiMsg.isStreaming = false
          aiMsg.isReasoningCollapsed = true
          aiMsg.resultData = result.result_json
          aiMsg.taskId = result.task_id
          if (aiMsg.resultData && aiMsg.resultData.length > 0) {
            aiMsg.resultColumns = Object.keys(aiMsg.resultData[0])
          }
          aiMsg.pageInfo = {
            total: result.page_info.total,
            page: result.page_info.page,
            page_size: result.page_info.page_size,
            total_pages: Math.ceil(result.page_info.total / result.page_info.page_size) || 1,
          }
        } else if (data.error) {
          aiMsg.error = data.error
          aiMsg.isStreaming = false
          ElMessage.error(data.error)
        }
      } catch {
        // ignore
      }
      scrollToBottom()
    }

    while (true) {
      // 处理人在回路审批（在读取新数据前检查，避免阻塞 SSE 流）
      if (pendingApproval) {
        const approval: ApprovalRequired = pendingApproval
        pendingApproval = null

        // 浏览器标签页关闭/刷新时，自动发送取消请求
        function onBeforeUnload() {
          const blob = new Blob(
            [JSON.stringify({ approval_id: approval.approval_id, approved: false, reason: '异常断开，已取消执行' })],
            { type: 'application/json' }
          )
          navigator.sendBeacon('/api/talk/query/approve', blob)
        }
        window.addEventListener('beforeunload', onBeforeUnload)

        // 30 秒超时倒计时（显示在 stage 文本中）
        let countdown = 30
        const countdownInterval = setInterval(() => {
          countdown--
          if (countdown >= 0) {
            aiMsg.stage = `等待用户确认 SQL 执行...（${countdown} 秒后自动取消）`
          }
        }, 1000)

        // 30 秒超时 Promise
        const timeoutPromise = new Promise<never>((_, reject) => {
          setTimeout(() => reject(new Error('timeout')), 30000)
        })

        try {
          await Promise.race([
            ElMessageBox.confirm(
              'SQL 已成功生成，是否执行：',
              'SQL 执行确认',
              {
                confirmButtonText: '执行',
                cancelButtonText: '取消',
                type: 'warning',
                distinguishCancelAndClose: true,
                closeOnClickModal: false,
                closeOnPressEscape: false,
              }
            ),
            timeoutPromise,
          ])
          clearInterval(countdownInterval)
          // 用户点击"执行"
          await approveExecution({ approval_id: approval.approval_id, approved: true })
          aiMsg.stage = '已批准，正在执行 SQL...'
          aiMsg.stages = [...(aiMsg.stages || []), '已批准，正在执行 SQL...']
        } catch (action: any) {
          clearInterval(countdownInterval)
          let reason: string
          if (action?.message === 'timeout') {
            ElMessageBox.close()
            reason = '用户确认超时，已取消执行'
          } else if (action === 'cancel') {
            reason = '用户取消'
          } else {
            reason = '用户关闭弹窗，已取消执行'
          }
          await approveExecution({ approval_id: approval.approval_id, approved: false, reason })
          aiMsg.stage = `SQL 执行已取消: ${reason}`
          aiMsg.stages = [...(aiMsg.stages || []), `SQL 执行已取消: ${reason}`]
        } finally {
          window.removeEventListener('beforeunload', onBeforeUnload)
        }
        scrollToBottom()
        // 继续 while 循环 — 后端已收到决策，将发送后续 SSE 数据
        continue
      }

      const { done, value } = await reader.read()
      if (done) {
        // 流结束后处理剩余未换行的数据
        if (leftover.trim()) {
          parseSSELine(leftover.trim())
        }
        break
      }

      leftover += decoder.decode(value, { stream: true })
      const lines = leftover.split('\n')
      leftover = lines.pop() || ''

      for (const line of lines) {
        parseSSELine(line)
      }
    }

    aiMsg.isStreaming = false
    if (!aiMsg.stage && !aiMsg.resultData && !aiMsg.error && !aiMsg.reasoning && (!aiMsg.stages || aiMsg.stages.length === 0)) {
      aiMsg.error = '查询未返回结果'
    }
  } catch (err: any) {
    aiMsg.error = err.message || '查询失败'
    aiMsg.isStreaming = false
    ElMessage.error(aiMsg.error)
  } finally {
    isStreaming.value = false
    scrollToBottom()
  }
}

async function handlePageChange(msg: ChatMessageData, page: number) {
  if (!msg.taskId) return
  try {
    const res = await queryPage(msg.taskId, page, 20)
    const pageData = res.data
    msg.resultData = pageData.items
    msg.pageInfo = {
      total: pageData.total,
      page: pageData.page,
      page_size: pageData.page_size,
      total_pages: pageData.total_pages,
    }
    if (msg.resultData && msg.resultData.length > 0) {
      msg.resultColumns = Object.keys(msg.resultData[0])
    }
  } catch (err: any) {
    ElMessage.error('分页查询失败: ' + (err.message || '未知错误'))
  }
}

function openChartPage(taskId: string) {
  window.open(`/chart/${taskId}`, '_blank')
}

watch(() => messages.value.length, scrollToBottom)
</script>

<style scoped>
.chat-page {
  display: flex;
  height: 100vh;
  overflow: hidden;
  background: #fff;
}

/* 左侧边栏 */
.chat-sidebar {
  width: 260px;
  flex-shrink: 0;
  background: #f9fafb;
  border-right: 1px solid #f3f4f6;
  overflow: hidden;
}

/* 右侧主区域 */
.chat-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: #fff;
  position: relative;
}

/* 消息列表 */
.chat-messages {
  flex: 1;
  overflow-y: auto;
  background: #fff;
}

/* 空状态 */
.chat-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: calc(100vh - 220px);
  padding: 40px 20px;
  text-align: center;
}

.empty-logo {
  width: 64px;
  height: 64px;
  border-radius: 20px;
  background: linear-gradient(135deg, #6366f1, #4f46e5);
  display: flex;
  align-items: center;
  justify-content: center;
  margin-bottom: 24px;
  box-shadow: 0 12px 32px rgba(79, 70, 229, 0.18);
}

.empty-logo svg {
  width: 40px;
  height: 40px;
}

.empty-title {
  font-size: 24px;
  font-weight: 700;
  color: #111827;
  margin: 0 0 24px;
  letter-spacing: 1px;
}

.mode-selector {
  display: flex;
  gap: 8px;
  margin-bottom: 32px;
}

.mode-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 16px;
  border-radius: 100px;
  border: 1px solid #e5e7eb;
  background: #fff;
  color: #4b5563;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.2s;
  font-family: inherit;
}

.mode-btn:hover {
  border-color: #c7d2fe;
  background: #f5f7ff;
}

.mode-btn.active {
  border-color: #4f46e5;
  background: #eef2ff;
  color: #4f46e5;
}

/* 消息列表容器 */
.messages-list {
  max-width: 900px;
  margin: 0 auto;
  padding: 32px 20px 160px;
}

/* 底部输入区 */
.chat-input-area {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  background: linear-gradient(to top, #fff 70%, transparent);
  padding: 24px 20px 16px;
}

.chat-footer-text {
  text-align: center;
  font-size: 12px;
  color: #9ca3af;
  margin-top: 10px;
}

@media (max-width: 860px) {
  .chat-sidebar {
    display: none;
  }

  .messages-list {
    padding-bottom: 140px;
  }
}
</style>
