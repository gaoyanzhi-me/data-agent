<template>
  <div :class="['chat-message', `chat-message--${message.role}`]">
    <!-- 用户消息：右对齐气泡 -->
    <template v-if="message.role === 'user'">
      <div class="message-row user-row">
        <div class="user-message-area">
          <div class="user-bubble">
            <div class="user-text">{{ message.content }}</div>
          </div>
          <div class="user-actions">
            <button class="action-icon" title="复制" @click.stop="handleCopy">
              <el-icon><CopyDocument /></el-icon>
            </button>
            <button
              v-if="message.taskId"
              class="action-icon delete"
              title="删除当前对话"
              @click.stop="handleDelete"
            >
              <el-icon><Delete /></el-icon>
            </button>
          </div>
        </div>
      </div>
    </template>

    <!-- AI 消息：左对齐内容 -->
    <template v-else>
      <div class="message-row assistant-row">
        <div class="assistant-avatar">
          <svg viewBox="0 0 1024 1024" width="22" height="22" fill="none" xmlns="http://www.w3.org/2000/svg">
            <path d="M512 170.667c188.587 0 341.333 152.747 341.333 341.333 0 188.587-152.747 341.333-341.333 341.333S170.667 700.587 170.667 512 323.413 170.667 512 170.667z" fill="#fff"/>
            <path d="M576 448H469.333L533.333 272 384 554.667h106.667L426.667 752 640 480l-64-32z" fill="#fbbf24"/>
          </svg>
        </div>
        <div class="assistant-content">
          <div class="assistant-name">智慧数仓</div>

          <!-- 阶段指示器 -->
          <div v-if="message.stage" class="stage-indicator">
            <span class="stage-dot" :class="{ streaming: message.isStreaming }"></span>
            <span>{{ message.stage }}</span>
          </div>

          <!-- 推理过程 -->
          <div v-if="message.reasoning" class="reasoning-block">
            <div class="reasoning-header" @click="isReasoningCollapsed = !isReasoningCollapsed">
              <el-icon><MagicStick /></el-icon>
              <span>深度思考</span>
              <el-icon class="reasoning-arrow" :class="{ expanded: !isReasoningCollapsed }"><ArrowDown /></el-icon>
            </div>
            <div
              v-show="!isReasoningCollapsed"
              class="reasoning-body markdown-body"
              v-html="renderMarkdown(message.reasoning)"
            />
          </div>

          <!-- 结果表格 -->
          <div v-if="hasResult" class="result-section">
            <ResultTable
              :data="message.resultData!"
              :columns="message.resultColumns!"
              :page-info="message.pageInfo!"
              :loading="message.isStreaming"
              @page-change="(p) => $emit('page-change', p)"
            />
          </div>

          <!-- 操作栏：与当前任务关联 -->
          <div v-if="message.taskId && !message.isStreaming" class="message-actions">
            <button
              class="action-chip chart-action"
              @click="$emit('chart', message.taskId!)"
            >
              <el-icon><TrendCharts /></el-icon>
              图表分析
            </button>
          </div>

          <!-- 错误提示 -->
          <el-alert
            v-if="message.error"
            :title="message.error"
            type="error"
            show-icon
            :closable="false"
            class="error-alert"
          />
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { ElMessage } from 'element-plus'
import { MagicStick, ArrowDown, TrendCharts, CopyDocument, Delete } from '@element-plus/icons-vue'
import ResultTable from './ResultTable.vue'
import { renderMarkdown } from '@/utils/markdown'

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
  totalRounds?: number
}

const props = withDefaults(defineProps<Props>(), {
  totalRounds: 1,
})

const emit = defineEmits<{
  (e: 'page-change', page: number): void
  (e: 'chart', taskId: string): void
  (e: 'delete-task', taskId: string): void
}>()

const isReasoningCollapsed = ref(true)

const hasResult = computed(
  () => !!(props.message.resultData && props.message.resultData.length > 0)
)

function handleCopy() {
  if (!props.message.content) return
  navigator.clipboard.writeText(props.message.content).then(() => {
    ElMessage.success('已复制')
  }).catch(() => {
    ElMessage.error('复制失败')
  })
}

function handleDelete() {
  if (!props.message.taskId) return
  emit('delete-task', props.message.taskId)
}
</script>

<style scoped>
.chat-message {
  margin-bottom: 24px;
  animation: fadeIn 0.3s ease;
}

@keyframes fadeIn {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

.message-row {
  display: flex;
  max-width: 900px;
  margin: 0 auto;
  padding: 0 20px;
}

.user-row {
  justify-content: flex-end;
}

.user-message-area {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  max-width: 80%;
}

.assistant-row {
  gap: 14px;
}

.user-bubble {
  background: linear-gradient(135deg, #eaf3ff 0%, #e0ecff 100%);
  border-radius: 18px;
  border-bottom-right-radius: 6px;
  padding: 10px 16px;
  color: #2553a6;
  font-size: 15px;
  line-height: 1.6;
  border: 1px solid rgba(189, 209, 245, 0.5);
  max-width: 100%;
  word-break: break-word;
}

.user-text {
  white-space: pre-wrap;
  word-break: break-word;
}

/* DeepSeek 风格：整个区域分上下两块，下面是按钮操作区 */
.user-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
  margin-top: 6px;
  opacity: 0;
  transition: opacity 0.2s;
}

.user-message-area:hover .user-actions,
.user-actions:focus-within {
  opacity: 1;
}

.action-icon {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  border: 1px solid #e5e7eb;
  background: #fff;
  color: #6b7280;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: all 0.2s;
  font-size: 14px;
  padding: 0;
  font-family: inherit;
}

.action-icon:hover {
  border-color: #c7d2fe;
  background: #f5f7ff;
  color: #4f46e5;
}

.action-icon.delete:hover {
  border-color: #fecaca;
  background: #fef2f2;
  color: #ef4444;
}

.assistant-avatar {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  background: linear-gradient(135deg, #6366f1, #4f46e5);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.assistant-content {
  flex: 1;
  min-width: 0;
}

.assistant-name {
  font-size: 13px;
  font-weight: 700;
  color: #111827;
  margin-bottom: 6px;
}

.stage-indicator {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #4f46e5;
  font-weight: 500;
  margin-bottom: 10px;
  padding: 6px 12px;
  background: #eef2ff;
  border-radius: 100px;
}

.stage-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #4f46e5;
}

.stage-dot.streaming {
  animation: pulse 1.4s infinite;
}

@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.4; transform: scale(1.3); }
}

.reasoning-block {
  margin-bottom: 12px;
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  overflow: hidden;
}

.reasoning-header {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  background: #f9fafb;
  color: #4b5563;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  user-select: none;
}

.reasoning-arrow {
  margin-left: auto;
  transition: transform 0.2s;
}

.reasoning-arrow.expanded {
  transform: rotate(180deg);
}

.reasoning-body {
  padding: 12px 14px;
  background: #fff;
  font-size: 14px;
  line-height: 1.7;
  color: #374151;
}

.result-section {
  margin-top: 4px;
}

.message-actions {
  display: flex;
  gap: 10px;
  margin-top: 14px;
}

.action-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 30px;
  padding: 0 12px;
  border-radius: 100px;
  border: 1px solid #e5e7eb;
  background: #fff;
  color: #4b5563;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.2s;
  font-family: inherit;
}

.action-chip:hover {
  border-color: #c7d2fe;
  background: #f5f7ff;
}

.chart-action {
  color: #4f46e5;
}

.chart-action:hover {
  border-color: #4f46e5;
  background: #eef2ff;
}

.error-alert {
  margin-top: 10px;
  border-radius: 12px;
}

@media (max-width: 640px) {
  .message-row {
    padding: 0 14px;
  }

  .user-bubble {
    max-width: 88%;
  }
}
</style>

<style>
/* 全局 Markdown 样式 */
.markdown-body {
  font-size: 15px;
  line-height: 1.75;
  color: #374151;
}

.markdown-body h1,
.markdown-body h2,
.markdown-body h3,
.markdown-body h4 {
  margin: 18px 0 10px;
  color: #111827;
  font-weight: 700;
}

.markdown-body p {
  margin: 10px 0;
}

.markdown-body ul,
.markdown-body ol {
  margin: 10px 0;
  padding-left: 22px;
}

.markdown-body li {
  margin: 4px 0;
}

.markdown-body code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  background: #f3f4f6;
  padding: 2px 6px;
  border-radius: 6px;
  font-size: 13px;
  color: #ef4444;
}

.markdown-body pre {
  background: #1f2937;
  color: #f3f4f6;
  padding: 16px;
  border-radius: 12px;
  overflow-x: auto;
  margin: 12px 0;
}

.markdown-body pre code {
  background: transparent;
  color: inherit;
  padding: 0;
  font-size: 13px;
  line-height: 1.6;
}

.markdown-body blockquote {
  border-left: 3px solid #e5e7eb;
  padding-left: 14px;
  margin: 12px 0;
  color: #6b7280;
}

.markdown-body table {
  border-collapse: collapse;
  width: 100%;
  margin: 12px 0;
}

.markdown-body th,
.markdown-body td {
  border: 1px solid #e5e7eb;
  padding: 8px 12px;
  text-align: left;
}

.markdown-body th {
  background: #f9fafb;
  font-weight: 600;
}
</style>
