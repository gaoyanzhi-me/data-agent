<template>
  <div class="chat-page">
    <!-- 左侧会话列表 -->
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

    <!-- 右侧对话区 -->
    <div class="chat-main">
      <!-- 顶部栏 -->
      <header class="chat-topbar">
        <div class="chat-topbar__left">
          <span class="chat-topbar__title">
            {{ store.currentSession?.title || '新对话' }}
          </span>
        </div>
        <div class="chat-topbar__right">
          <el-dropdown trigger="click">
            <span class="user-badge">
              {{ authStore.username || '用户' }}
              <el-icon><ArrowDown /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item @click="handleLogout">
                  <el-icon><SwitchButton /></el-icon>
                  退出登录
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <!-- 消息列表 -->
      <div class="chat-messages" ref="messagesRef">
        <!-- 空状态 -->
        <div v-if="messages.length === 0" class="chat-empty">
          <div class="chat-empty__logo">⚡</div>
          <h2>Data Agent</h2>
          <p class="chat-empty__desc">输入自然语言问题，AI 将自动转换为 SQL 并查询数据</p>
          <div class="chat-empty__examples">
            <span class="example-label">试试这些：</span>
            <el-tag
              v-for="q in exampleQueries"
              :key="q"
              class="example-tag"
              @click="queryText = q; handleSend(q)"
            >
              {{ q }}
            </el-tag>
          </div>
        </div>

        <!-- 消息列表 -->
        <ChatMessage
          v-for="(msg, idx) in messages"
          :key="idx"
          :message="msg"
          @page-change="(p) => handlePageChange(msg, p)"
        />
      </div>

      <!-- 底部输入区 -->
      <ChatInput
        v-model="queryText"
        :disabled="isStreaming"
        :show-chart-btn="!!lastTaskId"
        @send="handleSend"
        @chart="openChartPage"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, nextTick, watch, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowDown, SwitchButton } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useChatStore } from '@/stores/chat'
import { queryPage } from '@/api/query'
import SessionList from '@/components/SessionList.vue'
import ChatMessage from '@/components/ChatMessage.vue'
import type { ChatMessageData } from '@/components/ChatMessage.vue'
import ChatInput from '@/components/ChatInput.vue'
import type { QuerySSEResult, TaskDetailItem } from '@/types/api'

const authStore = useAuthStore()
const store = useChatStore()
const router = useRouter()

const queryText = ref('')
const isStreaming = ref(false)
const messages = ref<ChatMessageData[]>([])
const messagesRef = ref<HTMLElement>()
const lastTaskId = ref('')

const exampleQueries = [
  '上月华东区 GMV 是多少',
  '今年各产品的订单数量',
  '本月新增客户数',
]

onMounted(() => {
  store.fetchSessions()
})

// ---- 会话操作 ----

function handleNewChat() {
  messages.value = []
  lastTaskId.value = ''
  store.clearCurrentSession()
}

async function handleSelectSession(sessionId: string) {
  try {
    await store.fetchSessionDetail(sessionId)
    // 将 tasks 转换为 ChatMessage 列表
    if (store.currentSession) {
      messages.value = store.currentSession.tasks.map((t: TaskDetailItem) => ({
        role: t.role as 'user' | 'assistant',
        content: t.query_text || '',
        error: t.error || undefined,
        taskId: t.task_id,
      }))
      // 获取最后一个 assistant 消息的 taskId
      const lastAssistant = store.currentSession.tasks
        .filter((t: TaskDetailItem) => t.role === 'assistant' && t.task_id)
        .pop()
      if (lastAssistant) {
        lastTaskId.value = lastAssistant.task_id
        // 加载该 task 的数据
        await loadTaskData(lastAssistant.task_id)
      }
    }
  } catch (err: any) {
    ElMessage.error('加载会话失败: ' + (err.message || '未知错误'))
  }
}

async function loadTaskData(taskId: string) {
  try {
    const res = await queryPage(taskId, 1, 20)
    const pageData = res.data
    // 更新最后一条 AI 消息的数据
    const lastAi = [...messages.value].reverse().find((m) => m.role === 'assistant')
    if (lastAi) {
      lastAi.resultData = pageData.items
      if (pageData.items.length > 0) {
        lastAi.resultColumns = Object.keys(pageData.items[0])
      }
      lastAi.pageInfo = {
        total: pageData.total,
        page: pageData.page,
        page_size: pageData.page_size,
        total_pages: pageData.total_pages,
      }
    }
  } catch {
    // 静默失败，数据可能已过期
  }
}

async function handleDeleteSession(sessionId: string) {
  try {
    await store.removeSession(sessionId)
    ElMessage.success('会话已删除')
    if (store.currentSessionId === sessionId) {
      handleNewChat()
    }
  } catch (err: any) {
    ElMessage.error('删除失败: ' + (err.message || '未知错误'))
  }
}

function handleLoadMore() {
  store.fetchMoreSessions()
}

function handleLogout() {
  authStore.logout()
  router.push('/login')
}

// ---- 查询消息 ----

function scrollToBottom() {
  nextTick(() => {
    if (messagesRef.value) {
      messagesRef.value.scrollTop = messagesRef.value.scrollHeight
    }
  })
}

async function handleSend(text: string) {
  if (!text.trim() || isStreaming.value) return

  messages.value.push({ role: 'user', content: text })
  queryText.value = ''

  const aiMsg: ChatMessageData = {
    role: 'assistant',
    content: '',
    isStreaming: true,
  }
  messages.value.push(aiMsg)
  scrollToBottom()

  isStreaming.value = true

  try {
    const response = await fetch('/api/talk/query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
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

    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      leftover += decoder.decode(value, { stream: true })
      const lines = leftover.split('\n')
      leftover = lines.pop() || ''

      for (const line of lines) {
        if (!line.startsWith('data: ')) continue
        const dataStr = line.slice(6).trim()
        if (!dataStr) continue

        try {
          const data = JSON.parse(dataStr)

          if (data.stage) {
            aiMsg.stage = data.stage
            aiMsg.reasoning = ''
          } else if (data.message !== undefined) {
            aiMsg.reasoning = (aiMsg.reasoning || '') + data.message
          } else if (data.result) {
            const result: QuerySSEResult = data.result
            store.setQueryResult(result)
            if (result.session_id && !store.currentSessionId) {
              store.currentSessionId = result.session_id
              // 新会话：刷新会话列表
              store.fetchSessions()
            }
            aiMsg.stage = undefined
            aiMsg.isStreaming = false
            aiMsg.resultData = result.result_json
            aiMsg.taskId = result.task_id
            lastTaskId.value = result.task_id
            if (aiMsg.resultData && aiMsg.resultData.length > 0) {
              aiMsg.resultColumns = Object.keys(aiMsg.resultData[0])
            }
            aiMsg.pageInfo = result.page_info
          } else if (data.error) {
            aiMsg.error = data.error
            aiMsg.isStreaming = false
            ElMessage.error(data.error)
          }
        } catch {
          // ignore non-JSON lines
        }
        scrollToBottom()
      }
    }

    aiMsg.isStreaming = false
    if (!aiMsg.stage && !aiMsg.resultData && !aiMsg.error && !aiMsg.reasoning) {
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

function openChartPage() {
  if (lastTaskId.value) {
    window.open(`/chart/${lastTaskId.value}`, '_blank')
  }
}

watch(() => messages.value.length, scrollToBottom)
</script>

<style scoped>
.chat-page {
  display: flex;
  height: 100vh;
  overflow: hidden;
}

/* 左侧边栏 */
.chat-sidebar {
  width: 280px;
  flex-shrink: 0;
  border-right: 1px solid #e5e5ea;
  overflow: hidden;
}

/* 右侧主区域 */
.chat-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: #fff;
}

/* 顶部栏 */
.chat-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 56px;
  padding: 0 24px;
  border-bottom: 1px solid #e5e5ea;
  background: #fff;
  flex-shrink: 0;
}

.chat-topbar__left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.chat-topbar__title {
  font-size: 16px;
  font-weight: 600;
  color: #1a1a1a;
  max-width: 400px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chat-topbar__right {
  display: flex;
  align-items: center;
}

.user-badge {
  display: flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  font-size: 14px;
  color: #606266;
  padding: 6px 12px;
  border-radius: 6px;
  transition: background 0.15s;
}

.user-badge:hover {
  background: #f0f2f5;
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
  height: 100%;
  padding: 40px;
  text-align: center;
}

.chat-empty__logo {
  font-size: 56px;
  margin-bottom: 16px;
}

.chat-empty h2 {
  font-size: 24px;
  color: #1a1a1a;
  margin: 0 0 8px;
}

.chat-empty__desc {
  color: #909399;
  font-size: 14px;
  margin: 0 0 28px;
}

.chat-empty__examples {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  align-items: center;
}

.example-label {
  font-size: 13px;
  color: #909399;
  margin-right: 4px;
}

.example-tag {
  cursor: pointer;
  transition: all 0.2s;
  font-size: 13px;
}

.example-tag:hover {
  background: #409eff;
  color: #fff;
  border-color: #409eff;
}
</style>
