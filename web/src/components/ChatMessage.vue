<template>
  <div :class="['chat-message', `chat-message--${message.role}`]">
    <div class="chat-message__avatar">
      {{ message.role === 'user' ? '👤' : '🤖' }}
    </div>
    <div class="chat-message__body">
      <div class="chat-message__role">
        {{ message.role === 'user' ? '你' : 'Data Agent' }}
      </div>

      <!-- 用户消息 -->
      <div v-if="message.role === 'user'" class="chat-message__text">
        {{ message.content }}
      </div>

      <!-- AI 消息 -->
      <div v-else class="chat-message__ai">
        <!-- 阶段指示器 -->
        <div v-if="message.stage" class="stage-indicator">
          <el-icon v-if="message.isStreaming" class="is-loading"><Loading /></el-icon>
          <el-icon v-else><CircleCheck /></el-icon>
          <span>{{ message.stage }}</span>
        </div>

        <!-- 推理文本（可折叠） -->
        <div v-if="message.reasoning" class="reasoning-wrap">
          <div
            :class="['reasoning-content', { collapsed: isReasoningCollapsed && reasoningLength > 200 }]"
          >
            {{ message.reasoning }}
          </div>
          <el-button
            v-if="reasoningLength > 200"
            class="reasoning-toggle"
            text
            size="small"
            type="primary"
            @click="isReasoningCollapsed = !isReasoningCollapsed"
          >
            {{ isReasoningCollapsed ? '展开全部' : '收起' }}
          </el-button>
        </div>

        <!-- 结果表格 -->
        <div v-if="hasResult" class="result-table-wrap">
          <ResultTable
            :data="message.resultData!"
            :columns="message.resultColumns!"
            :page-info="message.pageInfo!"
            :loading="message.isStreaming"
            @page-change="(p) => $emit('page-change', p)"
          />
        </div>

        <!-- 错误提示 -->
        <el-alert
          v-if="message.error"
          :title="message.error"
          type="error"
          show-icon
          :closable="false"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { Loading, CircleCheck } from '@element-plus/icons-vue'
import ResultTable from './ResultTable.vue'

export interface ChatMessageData {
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

interface Props {
  message: ChatMessageData
}

const props = defineProps<Props>()

defineEmits<{
  (e: 'page-change', page: number): void
}>()

const isReasoningCollapsed = ref(true)

const reasoningLength = computed(() => props.message.reasoning?.length || 0)

const hasResult = computed(
  () => !!(props.message.resultData && props.message.resultData.length > 0)
)
</script>

<style scoped>
.chat-message {
  display: flex;
  gap: 12px;
  padding: 16px 24px;
}

.chat-message--assistant {
  background: #fff;
  border-bottom: 1px solid #f0f0f0;
}

.chat-message--user {
  background: #f9fbff;
  border-bottom: 1px solid #f0f0f0;
}

.chat-message__avatar {
  width: 36px;
  height: 36px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  flex-shrink: 0;
  border-radius: 6px;
  background: #f0f2f5;
}

.chat-message__body {
  flex: 1;
  min-width: 0;
}

.chat-message__role {
  font-size: 13px;
  font-weight: 600;
  color: #1a1a1a;
  margin-bottom: 6px;
}

.chat-message__text {
  font-size: 15px;
  color: #1a1a1a;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

/* 阶段指示器 */
.stage-indicator {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: #409eff;
  margin-bottom: 8px;
}

/* 推理文本 */
.reasoning-wrap {
  margin-bottom: 12px;
}

.reasoning-content {
  font-size: 14px;
  color: #4a4a4a;
  line-height: 1.7;
  white-space: pre-wrap;
  word-break: break-word;
}

.reasoning-content.collapsed {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.reasoning-toggle {
  margin-top: 4px;
  padding: 0;
  font-size: 13px;
}

/* 结果表格 */
.result-table-wrap {
  margin-top: 12px;
}
</style>
