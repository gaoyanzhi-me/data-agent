<template>
  <div class="session-list">
    <div class="session-list-header">
      <h2 class="session-logo">⚡ Data Agent</h2>
    </div>
    <el-button
      class="new-chat-btn"
      :icon="Plus"
      size="large"
      @click="$emit('new-chat')"
    >
      新对话
    </el-button>
    <div class="session-list-body" ref="listRef">
      <template v-if="!loading && sessions.length === 0">
        <div class="session-empty">
          <p>暂无对话记录</p>
        </div>
      </template>
      <template v-else>
        <div v-for="(group, gIdx) in groupedSessions" :key="gIdx" class="session-group">
          <div class="session-group-label">{{ group.label }}</div>
          <div
            v-for="s in group.items"
            :key="s.session_id"
            :class="['session-item', { active: s.session_id === currentId }]"
            @click="$emit('select', s.session_id)"
          >
            <span class="session-item-title">{{ s.title || '未命名会话' }}</span>
            <el-button
              class="session-delete-btn"
              :icon="Delete"
              size="small"
              text
              @click.stop="handleDelete(s)"
            />
          </div>
        </div>
        <div v-if="hasMore" class="session-load-more" v-loading="loadingMore">
          <el-button text size="small" :loading="loadingMore" @click="$emit('load-more')">
            加载更多
          </el-button>
        </div>
      </template>
    </div>
  </div>

  <!-- 删除确认弹窗 -->
  <el-dialog
    v-model="deleteVisible"
    title="删除会话"
    width="400px"
    :close-on-click-modal="false"
  >
    <p>确定要删除会话「{{ deleteTarget?.title || '未命名会话' }}」吗？</p>
    <p class="delete-warning">此操作将删除该会话下的所有对话记录，且不可恢复。</p>
    <template #footer>
      <el-button @click="deleteVisible = false">取消</el-button>
      <el-button type="danger" @click="confirmDelete">确定删除</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Plus, Delete } from '@element-plus/icons-vue'
import type { SessionListItem } from '@/types/api'

interface Props {
  sessions: SessionListItem[]
  currentId: string
  loading: boolean
  hasMore?: boolean
  loadingMore?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  hasMore: false,
  loadingMore: false,
})

const emit = defineEmits<{
  (e: 'select', sessionId: string): void
  (e: 'delete', sessionId: string): void
  (e: 'new-chat'): void
  (e: 'load-more'): void
}>()

const listRef = ref<HTMLElement>()

// 按时间分组
function getTimeGroupLabel(dateStr: string): string {
  const date = new Date(dateStr)
  const now = new Date()
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const yesterday = new Date(today.getTime() - 86400000)
  const target = new Date(date.getFullYear(), date.getMonth(), date.getDate())

  if (target.getTime() === today.getTime()) return '今天'
  if (target.getTime() === yesterday.getTime()) return '昨天'
  return '更早'
}

interface SessionGroup {
  label: string
  items: SessionListItem[]
}

const groupedSessions = computed<SessionGroup[]>(() => {
  const groups: Record<string, SessionListItem[]> = {}
  for (const s of props.sessions) {
    const label = getTimeGroupLabel(s.create_time)
    if (!groups[label]) groups[label] = []
    groups[label].push(s)
  }
  const order = ['今天', '昨天', '更早']
  return order
    .filter((label) => groups[label]?.length)
    .map((label) => ({ label, items: groups[label] }))
})

// 删除确认
const deleteVisible = ref(false)
const deleteTarget = ref<SessionListItem | null>(null)

function handleDelete(session: SessionListItem) {
  deleteTarget.value = session
  deleteVisible.value = true
}

function confirmDelete() {
  if (deleteTarget.value) {
    emit('delete', deleteTarget.value.session_id)
  }
  deleteVisible.value = false
  deleteTarget.value = null
}
</script>

<style scoped>
.session-list {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #f7f7f8;
}

.session-list-header {
  padding: 16px 16px 8px;
}

.session-logo {
  font-size: 18px;
  font-weight: 700;
  color: #1a1a1a;
  margin: 0;
  user-select: none;
}

.new-chat-btn {
  margin: 0 12px 12px;
}

.session-list-body {
  flex: 1;
  overflow-y: auto;
  padding: 0 8px;
}

.session-empty {
  text-align: center;
  color: #909399;
  padding: 40px 0;
  font-size: 14px;
}

.session-group {
  margin-bottom: 8px;
}

.session-group-label {
  padding: 8px 12px 4px;
  font-size: 12px;
  color: #909399;
  font-weight: 500;
}

.session-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.15s;
}

.session-item:hover {
  background: #ececf1;
}

.session-item.active {
  background: #e5e5ea;
}

.session-item-title {
  flex: 1;
  font-size: 14px;
  color: #1a1a1a;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-delete-btn {
  opacity: 0;
  transition: opacity 0.15s;
  color: #909399;
}

.session-item:hover .session-delete-btn {
  opacity: 1;
}

.session-delete-btn:hover {
  color: #f56c6c;
}

.session-load-more {
  text-align: center;
  padding: 12px 0;
}

.delete-warning {
  color: #909399;
  font-size: 13px;
  margin-top: 8px;
}
</style>
