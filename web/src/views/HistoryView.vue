<template>
  <div class="history-view">
    <header class="page-header">
      <h3>历史对话</h3>
    </header>

    <div class="history-content">
      <el-table
        :data="store.sessions"
        v-loading="store.sessionsLoading"
        stripe
        style="width: 100%"
        @row-click="goToSession"
      >
        <el-table-column prop="session_id" label="会话 ID" min-width="200" show-overflow-tooltip />
        <el-table-column prop="title" label="标题" min-width="200">
          <template #default="{ row }">
            {{ row.title || '未命名会话' }}
          </template>
        </el-table-column>
        <el-table-column prop="message_count" label="对话轮数" width="100" align="center" />
        <el-table-column prop="create_time" label="创建时间" width="180" />
        <el-table-column label="操作" width="200" align="center">
          <template #default="{ row }">
            <el-button size="small" type="primary" link @click.stop="goToSession(row)">
              查看
            </el-button>
            <el-popconfirm
              title="确定删除此会话？"
              @confirm="handleDeleteSession(row.session_id)"
            >
              <template #reference>
                <el-button size="small" type="danger" link @click.stop>
                  删除
                </el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>

      <!-- 分页 -->
      <div class="history-pagination" v-if="store.sessionsTotal > 0">
        <el-pagination
          background
          layout="total, prev, pager, next"
          :total="store.sessionsTotal"
          :page-size="20"
          @current-change="handlePageChange"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useChatStore } from '@/stores/chat'

const store = useChatStore()
const router = useRouter()

onMounted(() => {
  store.fetchSessions()
})

function goToSession(row: { session_id: string }) {
  router.push(`/session/${row.session_id}`)
}

function handlePageChange(page: number) {
  store.fetchSessions(page)
}

async function handleDeleteSession(sessionId: string) {
  try {
    await store.removeSession(sessionId)
    ElMessage.success('会话已删除')
  } catch {
    ElMessage.error('删除失败')
  }
}
</script>

<style scoped>
.history-view {
  height: 100vh;
  display: flex;
  flex-direction: column;
  background: #fff;
}

.page-header {
  padding: 16px 24px;
  border-bottom: 1px solid #ebeef5;
}

.page-header h3 {
  font-size: 16px;
  font-weight: 600;
  color: #303133;
}

.history-content {
  flex: 1;
  padding: 24px;
  overflow-y: auto;
}

.history-pagination {
  margin-top: 24px;
  display: flex;
  justify-content: center;
}
</style>
