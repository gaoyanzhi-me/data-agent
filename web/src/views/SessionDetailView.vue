<template>
  <div class="session-detail-view">
    <header class="page-header">
      <el-button :icon="ArrowLeft" @click="router.push('/history')">返回</el-button>
      <h3>{{ store.currentSession?.title || '会话详情' }}</h3>
      <div class="header-meta">
        <span>会话 ID: {{ sessionId }}</span>
        <span>创建时间: {{ formatTimestamp(store.currentSession?.create_time ?? 0) }}</span>
      </div>
    </header>

    <div class="detail-content" v-loading="loading">
      <div v-if="store.currentSession?.tasks.length === 0 && !loading" class="empty-state">
        <el-empty description="该会话暂无对话" />
      </div>

      <div
        v-for="task in store.currentSession?.tasks"
        :key="task.task_id"
        class="task-card"
      >
        <!-- user 消息 -->
        <div class="task-user">
          <span class="task-role">👤 用户</span>
          <span class="task-time">{{ formatTimestamp(task.create_time) }}</span>
          <div class="task-text">{{ task.query_text }}</div>
        </div>

        <!-- assistant 消息 -->
        <div class="task-assistant">
          <div class="task-assistant-header">
            <span class="task-role">🤖 智慧数仓</span>
            <el-tag v-if="task.error" type="danger" size="small">错误</el-tag>
            <el-tag v-else-if="task.row_count !== null" type="success" size="small">
              {{ task.row_count }} 条结果
            </el-tag>
          </div>
          <div v-if="task.error" class="task-error">
            <el-alert :title="task.error" type="error" :closable="false" />
          </div>
          <!-- 查看数据按钮 -->
          <div class="task-actions" v-if="task.row_count !== null && task.row_count! > 0">
            <el-button size="small" type="primary" @click="viewData(task.task_id)">
              查看数据
            </el-button>
            <el-button size="small" @click="analyzeChart(task.task_id)">
              图表分析
            </el-button>
          </div>

          <!-- 数据预览表格 -->
          <div v-if="taskData[task.task_id]" class="task-data-table">
            <el-table
              :data="taskData[task.task_id]"
              border
              stripe
              size="small"
              max-height="300"
            >
              <el-table-column
                v-for="col in taskColumns[task.task_id]"
                :key="col"
                :prop="col"
                :label="col"
                :min-width="120"
                show-overflow-tooltip
              />
            </el-table>
            <div class="task-pagination" v-if="taskPages[task.task_id]">
              <el-pagination
                size="small"
                background
                layout="prev, pager, next"
                :total="taskPages[task.task_id].total"
                :page-size="taskPages[task.task_id].page_size"
                @current-change="(p: number) => viewData(task.task_id, p)"
              />
            </div>
          </div>

          <!-- 图表区域 -->
          <div v-if="taskCharts[task.task_id]" class="task-chart">
            <div
              v-for="(chart, name) in taskCharts[task.task_id]"
              :key="name"
              class="chart-wrapper"
            >
              <!-- 饼图：使用 PieChartPanel（自带控制栏 + 统计栏） -->
              <PieChartPanel
                v-if="chart.meta?.type === 'pie'"
                :pie-meta="chart.meta"
                :pie-option="chart.data"
              />
              <!-- 折线图 v2：使用 LineChartPanel（自带交互控制） -->
              <LineChartPanel
                v-else-if="chart.meta?.type === 'line'"
                :line-meta="chart.meta"
                :line-option="chart.data"
              />
              <!-- 其他图表：原有渲染方式 -->
              <div
                v-else
                class="chart-container"
                :ref="(el) => setChartRef(task.task_id, name, el as HTMLElement)"
              />
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import * as echarts from 'echarts'
import { useChatStore } from '@/stores/chat'
import { queryPage } from '@/api/query'
import { analyzeChart as analyzeChartApi } from '@/api/chart'
import PieChartPanel from '@/components/PieChartPanel.vue'
import LineChartPanel from '@/components/LineChartPanel.vue'
import type { ChartOption } from '@/types/api'

const store = useChatStore()
const route = useRoute()
const router = useRouter()
const sessionId = route.params.sessionId as string
const loading = ref(true)

function formatTimestamp(ts: number): string {
  const date = new Date(ts * 1000)
  const pad = (n: number) => n.toString().padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

// 任务数据缓存
const taskData = reactive<Record<string, any[]>>({})
const taskColumns = reactive<Record<string, string[]>>({})
const taskPages = reactive<Record<string, { total: number; page_size: number }>>({})
const taskCharts = reactive<Record<string, Record<string, ChartOption>>>({})
const chartInstances: Record<string, Record<string, echarts.ECharts>> = {}

function setChartRef(taskId: string, chartName: string, el: HTMLElement | null) {
  if (!el) return
  if (!chartInstances[taskId]) chartInstances[taskId] = {}
  // 避免重复初始化（Vue 可能多次调用 ref callback）
  if (chartInstances[taskId][chartName]) {
    chartInstances[taskId][chartName].dispose()
  }
  chartInstances[taskId][chartName] = echarts.init(el)
}

onMounted(async () => {
  try {
    await store.fetchSessionDetail(sessionId)
  } catch {
    ElMessage.error('加载会话详情失败')
  } finally {
    loading.value = false
  }
})

async function viewData(taskId: string, page = 1) {
  try {
    const res = await queryPage(taskId, page, 20)
    const data = res.data
    taskData[taskId] = data.items
    taskPages[taskId] = { total: data.total, page_size: data.page_size }
    if (data.items.length > 0) {
      taskColumns[taskId] = Object.keys(data.items[0])
    }
  } catch (err: any) {
    ElMessage.error('加载数据失败: ' + (err.message || '未知错误'))
  }
}

async function analyzeChart(taskId: string) {
  if (taskCharts[taskId]) {
    delete taskCharts[taskId]
    return
  }

  try {
    const res = await analyzeChartApi({ task_id: taskId })
    const chartData = res.data

    if (!chartData.analyzable) {
      ElMessage.warning(chartData.reason || '数据不可图表化')
      return
    }

    taskCharts[taskId] = chartData.charts
    await nextTick()

    // 渲染非交互式图表的 ECharts（饼图/折线图由各自 Panel 组件自行管理）
    for (const [name, chart] of Object.entries(chartData.charts)) {
      // 跳过饼图和折线图（由各自 Panel 组件自行渲染）
      if (chart.meta?.type === 'pie' || chart.meta?.type === 'line') continue

      const instance = chartInstances[taskId]?.[name]
      const option = chart?.data ?? chart
      if (instance) {
        instance.setOption(option as any, true)
        setTimeout(() => instance.resize(), 100)
      }
    }
  } catch (err: any) {
    ElMessage.error('图表分析失败: ' + (err.message || '未知错误'))
  }
}
</script>

<style scoped>
.session-detail-view {
  height: 100vh;
  display: flex;
  flex-direction: column;
  background: #fff;
}

.page-header {
  padding: 16px 24px;
  border-bottom: 1px solid #ebeef5;
  display: flex;
  align-items: center;
  gap: 16px;
}

.page-header h3 {
  font-size: 16px;
  font-weight: 600;
  color: #303133;
  flex: 1;
}

.header-meta {
  display: flex;
  gap: 24px;
  font-size: 12px;
  color: #909399;
}

.detail-content {
  flex: 1;
  padding: 24px;
  overflow-y: auto;
}

.task-card {
  margin-bottom: 24px;
  border: 1px solid #ebeef5;
  border-radius: 12px;
  overflow: hidden;
}

.task-user {
  padding: 16px 20px;
  background: #f5f7fa;
  border-bottom: 1px solid #ebeef5;
}

.task-role {
  font-size: 12px;
  color: #909399;
  font-weight: 500;
}

.task-time {
  font-size: 12px;
  color: #c0c4cc;
  margin-left: 12px;
}

.task-text {
  margin-top: 8px;
  font-size: 14px;
  color: #303133;
  line-height: 1.6;
}

.task-assistant {
  padding: 16px 20px;
}

.task-assistant-header {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

.task-error {
  margin-bottom: 12px;
}

.task-actions {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}

.task-data-table {
  margin-top: 16px;
}

.task-pagination {
  padding: 12px 0;
  display: flex;
  justify-content: center;
}

.task-chart {
  margin-top: 16px;
}

.chart-wrapper {
  margin-bottom: 16px;
}

/* 饼图包装器需要更大高度（含控制栏） */
.chart-wrapper:has(.pie-panel) {
  min-height: 480px;
}

.chart-container {
  width: 100%;
  height: 350px;
  margin-bottom: 16px;
}
</style>
