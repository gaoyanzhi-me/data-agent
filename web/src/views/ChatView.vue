<template>
  <div class="chat-view">
    <header class="chat-header">
      <h3>对话查询</h3>
      <div class="header-actions">
        <el-button :icon="Plus" @click="newChat">新对话</el-button>
      </div>
    </header>

    <div class="chat-messages" ref="messagesRef">
      <div v-if="isEmpty" class="empty-state">
        <el-empty description="输入自然语言问题，AI 将自动转换为 SQL 并查询数据" />
        <div class="example-queries">
          <p class="example-title">试试这些：</p>
          <el-tag
            v-for="q in exampleQueries"
            :key="q"
            class="example-tag"
            @click="queryText = q; sendQuery()"
          >
            {{ q }}
          </el-tag>
        </div>
      </div>

      <div
        v-for="(msg, idx) in messages"
        :key="idx"
        :class="['message-item', msg.role]"
      >
        <div class="message-avatar">
          {{ msg.role === 'user' ? '👤' : '🤖' }}
        </div>
        <div class="message-content">
          <div class="message-role">{{ msg.role === 'user' ? '你' : 'Data Agent' }}</div>

          <div v-if="msg.role === 'user'" class="message-text">{{ msg.content }}</div>

          <div v-else class="ai-message">
            <div v-if="msg.stage" class="stage-indicator">
              <el-icon class="is-loading" v-if="msg.isStreaming"><Loading /></el-icon>
              <el-icon v-else><CircleCheck /></el-icon>
              {{ msg.stage }}
            </div>
            <div v-if="msg.reasoning" class="reasoning-text">{{ msg.reasoning }}</div>
            <div v-if="hasResult(msg)" class="result-table-wrap">
              <el-table
                :data="msg.resultData"
                border stripe size="small"
                max-height="400"
                style="width: 100%"
              >
                <el-table-column
                  v-for="col in msg.resultColumns"
                  :key="col"
                  :prop="col"
                  :label="col"
                  :min-width="120"
                  show-overflow-tooltip
                />
              </el-table>
              <div v-if="msg.pageInfo" class="table-pagination">
                <span class="total-info">
                  共 {{ msg.pageInfo.total }} 条，第 {{ msg.pageInfo.page }}/{{ msg.pageInfo.total_pages }} 页
                </span>
                <el-pagination
                  small background
                  layout="prev, pager, next"
                  :total="msg.pageInfo.total"
                  :page-size="msg.pageInfo.page_size"
                  :current-page="msg.pageInfo.page"
                  @current-change="(p: number) => handlePageChange(msg, p)"
                />
              </div>
            </div>
            <el-alert
              v-if="msg.error"
              :title="msg.error"
              type="error"
              show-icon
              :closable="false"
            />
          </div>
        </div>
      </div>
    </div>

    <div class="chat-input-area">
      <el-input
        v-model="queryText"
        type="textarea"
        :rows="2"
        placeholder="输入自然语言查询，例如：上月华东区 GMV 是多少？"
        :disabled="isStreaming"
        @keydown.enter.exact.prevent="sendQuery"
      />
      <el-button
        type="primary"
        :icon="Promotion"
        :loading="isStreaming"
        :disabled="!queryText.trim()"
        @click="sendQuery"
      >
        发送
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, nextTick, watch } from 'vue'
import { Promotion, Plus, Loading, CircleCheck } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { useChatStore } from '@/stores/chat'
import type { QuerySSEResult } from '@/types/api'
import { queryPage } from '@/api/query'

interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  stage?: string
  reasoning?: string
  resultData?: any[]
  resultColumns?: string[]
  pageInfo?: {
    total: number
    page: number
    page_size: number
    total_pages: number
  }
  error?: string
  taskId?: string
  isStreaming?: boolean
}

const store = useChatStore()
const queryText = ref('')
const isStreaming = ref(false)
const messages = ref<ChatMessage[]>([])
const messagesRef = ref<HTMLElement>()

const isEmpty = computed(() => messages.value.length === 0)

const exampleQueries = [
  '上月华东区 GMV 是多少',
  '今年各产品的订单数量',
  '本月新增客户数',
]

function hasResult(msg: ChatMessage): boolean {
  return !!(msg.resultData && msg.resultData.length > 0)
}

function newChat() {
  messages.value = []
  store.currentSessionId = ''
  store.lastQueryResult = null
}

function scrollToBottom() {
  nextTick(() => {
    if (messagesRef.value) {
      messagesRef.value.scrollTop = messagesRef.value.scrollHeight
    }
  })
}

async function sendQuery() {
  const text = queryText.value.trim()
  if (!text || isStreaming.value) return

  messages.value.push({ role: 'user', content: text })
  queryText.value = ''

  const aiMsg: ChatMessage = {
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
            }
            aiMsg.stage = undefined
            aiMsg.isStreaming = false
            aiMsg.resultData = result.result_json
            aiMsg.taskId = result.task_id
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

async function handlePageChange(msg: ChatMessage, page: number) {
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

watch(() => messages.value.length, scrollToBottom)
</script>

<style scoped>
.chat-view {
  height: 100vh;
  display: flex;
  flex-direction: column;
  background: #fff;
}

.chat-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 24px;
  border-bottom: 1px solid #ebeef5;
  background: #fff;
}

.chat-header h3 {
  font-size: 16px;
  font-weight: 600;
  color: #303133;
}

.chat-messages {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
}

.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 400px;
}

.example-queries {
  margin-top: 24px;
  text-align: center;
}

.example-title {
  color: #909399;
  font-size: 13px;
  margin-bottom: 12px;
}

.example-tag {
  margin: 4px 6px;
  cursor: pointer;
  transition: all 0.2s;
}

.example-tag:hover {
  transform: translateY(-1px);
}

.message-item {
  display: flex;
  gap: 12px;
  margin-bottom: 24px;
}

.message-item.user {
  flex-direction: row-reverse;
}

.message-avatar {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  background: #f0f2f5;
  flex-shrink: 0;
}

.message-item.user .message-avatar {
  background: #e6f7ff;
}

.message-content {
  max-width: 75%;
}

.message-role {
  font-size: 12px;
  color: #909399;
  margin-bottom: 4px;
}

.message-item.user .message-role {
  text-align: right;
}

.message-text {
  background: #f0f2f5;
  padding: 10px 16px;
  border-radius: 12px;
  font-size: 14px;
  line-height: 1.6;
  color: #303133;
  word-break: break-word;
}

.ai-message {
  font-size: 14px;
}

.stage-indicator {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 0;
  color: #409eff;
  font-weight: 500;
}

.reasoning-text {
  color: #606266;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  margin: 8px 0;
}

.result-table-wrap {
  margin-top: 12px;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid #ebeef5;
}

.table-pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  background: #fafafa;
}

.total-info {
  font-size: 13px;
  color: #909399;
}

.chat-input-area {
  display: flex;
  gap: 12px;
  padding: 16px 24px;
  border-top: 1px solid #ebeef5;
  background: #fff;
  align-items: flex-end;
}

.chat-input-area .el-textarea {
  flex: 1;
}
</style>
