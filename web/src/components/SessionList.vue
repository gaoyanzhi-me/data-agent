<template>
  <div class="session-list">
    <div class="session-list-header">
      <div class="brand">
        <svg viewBox="0 0 1024 1024" width="28" height="28" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect width="1024" height="1024" rx="220" fill="#EEF2FF"/>
          <path d="M512 240c176.731 0 320 71.634 320 160s-143.269 160-320 160S192 588.366 192 500c0-88.366 143.269-160 320-160z" fill="#4F46E5"/>
          <path d="M192 496v176c0 88.366 143.269 160 320 160s320-71.634 320-160V496" stroke="#4F46E5" stroke-width="52" stroke-linecap="round"/>
          <path d="M192 336v160c0 88.366 143.269 160 320 160s320-71.634 320-160V336" stroke="#6366F1" stroke-width="52" stroke-linecap="round"/>
          <path d="M680 280l128-96v96" stroke="#4F46E5" stroke-width="48" stroke-linecap="round" stroke-linejoin="round"/>
          <path d="M680 184l128 96" stroke="#4F46E5" stroke-width="48" stroke-linecap="round"/>
        </svg>
        <span>智慧数仓</span>
      </div>
      <div class="header-actions">
        <button class="icon-btn" title="搜索" @click="showSearch = !showSearch">
          <el-icon><Search /></el-icon>
        </button>
        <button class="icon-btn" title="新窗口" @click="$emit('new-chat')">
          <el-icon><Plus /></el-icon>
        </button>
      </div>
    </div>

    <button class="new-chat-btn" @click="$emit('new-chat')">
      <el-icon :size="16"><CirclePlus /></el-icon>
      开启新对话
    </button>

    <div class="session-search" v-if="showSearch">
      <input
        v-model="searchKeyword"
        type="text"
        placeholder="搜索会话..."
      >
    </div>

    <div class="session-list-body" ref="listRef">
      <template v-if="!loading && filteredSessions.length === 0">
        <div class="session-empty">暂无对话</div>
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
            <div class="session-item-info">
              <span class="session-item-title">{{ s.title || '未命名会话' }}</span>
              <span class="session-item-time">{{ formatTime(s.create_time) }}</span>
            </div>
            <button class="delete-btn" @click.stop="handleDelete(s)">
              <el-icon><Close /></el-icon>
            </button>
          </div>
        </div>
        <div v-if="hasMore" class="session-load-more">
          <button :disabled="loadingMore" @click="$emit('load-more')">
            {{ loadingMore ? '加载中...' : '加载更多' }}
          </button>
        </div>
      </template>
    </div>

    <div class="session-list-footer">
      <div class="user-profile">
        <div class="user-avatar">{{ userInitial }}</div>
        <span class="user-name">{{ username }}</span>
      </div>
      <button class="icon-btn" title="退出登录" @click="handleLogout">
        <el-icon><SwitchButton /></el-icon>
      </button>
    </div>
  </div>

  <!-- 删除确认弹窗 -->
  <el-dialog
    v-model="deleteVisible"
    title="删除会话"
    width="360px"
    :close-on-click-modal="false"
    align-center
  >
    <p>确定删除会话「{{ deleteTarget?.title || '未命名会话' }}」？</p>
    <template #footer>
      <el-button round @click="deleteVisible = false">取消</el-button>
      <el-button round type="danger" @click="confirmDelete">删除</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Plus, CirclePlus, Search, Close, SwitchButton } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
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

const router = useRouter()
const authStore = useAuthStore()
const listRef = ref<HTMLElement>()
const showSearch = ref(false)
const searchKeyword = ref('')

const username = computed(() => authStore.username || '用户')
const userInitial = computed(() => {
  const name = authStore.username || '用'
  return name.charAt(0).toUpperCase()
})

const filteredSessions = computed(() => {
  if (!searchKeyword.value.trim()) return props.sessions
  const kw = searchKeyword.value.trim().toLowerCase()
  return props.sessions.filter((s) => (s.title || '').toLowerCase().includes(kw))
})

function toDate(ts: number): Date {
  // Unix 时间戳（秒）→ Date
  return new Date(ts * 1000)
}

function getTimeGroupLabel(ts: number): string {
  const date = toDate(ts)
  const now = new Date()
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const yesterday = new Date(today.getTime() - 86400000)
  const target = new Date(date.getFullYear(), date.getMonth(), date.getDate())

  if (target.getTime() === today.getTime()) return '今天'
  if (target.getTime() === yesterday.getTime()) return '昨天'
  return '更早'
}

function formatTime(ts: number): string {
  const date = toDate(ts)
  const pad = (n: number) => n.toString().padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

interface SessionGroup {
  label: string
  items: SessionListItem[]
}

const groupedSessions = computed<SessionGroup[]>(() => {
  const groups: Record<string, SessionListItem[]> = {}
  for (const s of filteredSessions.value) {
    const label = getTimeGroupLabel(s.create_time)
    if (!groups[label]) groups[label] = []
    groups[label].push(s)
  }
  const order = ['今天', '昨天', '更早']
  return order
    .filter((label) => groups[label]?.length)
    .map((label) => ({ label, items: groups[label] }))
})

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

function handleLogout() {
  authStore.logout()
  router.push('/login')
}
</script>

<style scoped>
.session-list {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #f9fafb;
}

.session-list-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18px 16px 14px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 16px;
  font-weight: 700;
  color: #111827;
}

.header-actions {
  display: flex;
  gap: 6px;
}

.icon-btn {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  border: none;
  background: transparent;
  color: #6b7280;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: all 0.2s;
}

.icon-btn:hover {
  background: #f3f4f6;
  color: #111827;
}

.new-chat-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  margin: 0 14px 12px;
  height: 40px;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  background: #fff;
  color: #374151;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.2s;
  font-family: inherit;
}

.new-chat-btn:hover {
  border-color: #d1d5db;
  background: #f3f4f6;
}

.session-search {
  padding: 0 14px 12px;
}

.session-search input {
  width: 100%;
  height: 36px;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 0 12px;
  font-size: 13px;
  outline: none;
  background: #fff;
  font-family: inherit;
}

.session-search input:focus {
  border-color: #4f46e5;
}

.session-list-body {
  flex: 1;
  overflow-y: auto;
  padding: 0 10px;
}

.session-empty {
  padding: 40px 16px;
  text-align: center;
  color: #9ca3af;
  font-size: 13px;
}

.session-group {
  margin-bottom: 8px;
}

.session-group-label {
  padding: 8px 12px 4px;
  font-size: 12px;
  color: #9ca3af;
  font-weight: 500;
}

.session-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 10px;
  cursor: pointer;
  transition: all 0.15s;
  margin-bottom: 2px;
}

.session-item:hover {
  background: #f3f4f6;
}

.session-item.active {
  background: #fff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04);
}

.session-item-title {
  flex: 1;
  font-size: 13px;
  color: #374151;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-item.active .session-item-title {
  color: #111827;
  font-weight: 600;
}

.session-item-info {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.session-item-time {
  font-size: 11px;
  color: #9ca3af;
  line-height: 1;
}

.delete-btn {
  width: 22px;
  height: 22px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: #9ca3af;
  display: flex;
  align-items: center;
  justify-content: center;
  opacity: 0;
  cursor: pointer;
  transition: all 0.15s;
}

.session-item:hover .delete-btn {
  opacity: 1;
}

.delete-btn:hover {
  background: #fee2e2;
  color: #ef4444;
}

.session-load-more {
  text-align: center;
  padding: 12px 0;
}

.session-load-more button {
  background: transparent;
  border: none;
  color: #6b7280;
  font-size: 13px;
  cursor: pointer;
  padding: 6px 12px;
  border-radius: 8px;
  transition: all 0.15s;
  font-family: inherit;
}

.session-load-more button:hover:not(:disabled) {
  background: #f3f4f6;
  color: #111827;
}

.session-list-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-top: 1px solid #f3f4f6;
}

.user-profile {
  display: flex;
  align-items: center;
  gap: 10px;
}

.user-avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  background: linear-gradient(135deg, #6366f1, #4f46e5);
  color: #fff;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  font-weight: 700;
}

.user-name {
  font-size: 13px;
  color: #374151;
  font-weight: 500;
}
</style>
