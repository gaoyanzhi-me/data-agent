<template>
  <div class="chart-page">
    <!-- 顶部标题栏 -->
    <header class="chart-header">
      <div class="chart-header__left">
        <el-button :icon="ArrowLeft" @click="handleBack" text>返回</el-button>
        <span class="chart-header__divider">|</span>
        <span class="chart-header__title">
          图表分析 — "{{ pageTitle }}"
        </span>
      </div>
      <span class="chart-header__logo">⚡ 智慧数仓</span>
    </header>

    <!-- 内容区域 -->
    <div class="chart-content" v-loading="loading">
      <!-- 错误状态 -->
      <template v-if="error">
        <div class="chart-error">
          <el-empty :description="error">
            <el-button type="primary" @click="loadData">重试</el-button>
          </el-empty>
        </div>
      </template>

      <!-- 不可图表化 -->
      <template v-else-if="!loading && chartData && !chartData.analyzable">
        <div class="chart-unavailable">
          <el-empty :description="chartData.reason || '当前查询结果不支持图表化展示'">
            <template v-if="pageData">
              <span class="chart-unavailable__hint">
                以下为数据明细，您可以查看原始数据
              </span>
            </template>
          </el-empty>
        </div>
      </template>

      <!-- 可图表化：配置面板 + 图表 + 数据明细 -->
      <template v-else-if="!loading && chartData?.analyzable">
        <!-- 配置面板（如果有字段元数据） -->
        <div class="chart-config-section" v-if="chartData.fields">
          <ChartConfigPanel
            :fields="chartData.fields"
            :config="chartData.config ?? null"
            @generate="onUserConfig"
          />
        </div>

        <!-- 图表区域 -->
        <div class="chart-section">
          <ChartGrid :charts="chartData.charts" />
        </div>
      </template>

      <!-- 数据明细 -->
      <div class="chart-table-section" v-if="pageData">
        <div class="chart-table-section__header">
          <h4>数据明细</h4>
        </div>
        <el-table
          :data="pageData.items"
          border
          stripe
          size="small"
          :max-height="400"
          style="width: 100%"
        >
          <el-table-column
            v-for="col in tableColumns"
            :key="col"
            :prop="col"
            :label="col"
            :min-width="120"
            show-overflow-tooltip
          />
        </el-table>
        <div class="chart-table-pagination">
          <span class="chart-table-pagination__total">
            共 {{ pageData.total }} 条，第 {{ pageData.page }}/{{ pageData.total_pages }} 页
          </span>
          <el-pagination
            size="small"
            background
            layout="prev, pager, next"
            :total="pageData.total"
            :page-size="pageData.page_size"
            :current-page="currentPage"
            @current-change="handlePageChange"
          />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { analyzeChart } from '@/api/chart'
import { queryPage } from '@/api/query'
import ChartGrid from '@/components/ChartGrid.vue'
import ChartConfigPanel from '@/components/ChartConfigPanel.vue'
import type { ChartData, ChartConfig } from '@/types/api'

const route = useRoute()
const router = useRouter()
const taskId = route.params.taskId as string

const loading = ref(true)
const error = ref('')
const chartData = ref<ChartData | null>(null)
const pageData = ref<{
  items: any[]
  total: number
  page: number
  page_size: number
  total_pages: number
} | null>(null)
const currentPage = ref(1)

/** 当前用户配置（用于重新请求） */
const currentUserConfig = ref<ChartConfig | null>(null)

const pageTitle = computed(() => {
  if (chartData.value?.query_text) {
    return chartData.value.query_text
  }
  return `查询 #${taskId.slice(0, 8)}`
})

const tableColumns = computed(() => {
  if (pageData.value?.items?.length) {
    return Object.keys(pageData.value.items[0])
  }
  return []
})

onMounted(() => {
  loadData()
})

async function loadData(config?: ChartConfig | null) {
  loading.value = true
  error.value = ''
  chartData.value = null

  try {
    const [chartRes, pageRes] = await Promise.all([
      analyzeChart({
        task_id: taskId,
        chart_config: config || undefined,
      }),
      queryPage(taskId, currentPage.value, 20),
    ])

    chartData.value = chartRes.data
    if (config) {
      currentUserConfig.value = config
    }

    const page = pageRes.data
    pageData.value = {
      items: page.items,
      total: page.total,
      page: page.page,
      page_size: page.page_size,
      total_pages: page.total_pages,
    }
  } catch (err: any) {
    const msg = err?.response?.data?.detail || err?.message || '加载图表数据失败'
    error.value = msg
    ElMessage.error(msg)
  } finally {
    loading.value = false
  }
}

/** 用户点击配置面板"生成图表" */
function onUserConfig(config: ChartConfig) {
  loadData(config)
}

async function handlePageChange(nextPage: number) {
  currentPage.value = nextPage
  try {
    const res = await queryPage(taskId, nextPage, 20)
    const page = res.data
    pageData.value = {
      items: page.items,
      total: page.total,
      page: page.page,
      page_size: page.page_size,
      total_pages: page.total_pages,
    }
  } catch (err: any) {
    ElMessage.error('分页查询失败: ' + (err.message || '未知错误'))
  }
}

function handleBack() {
  router.push('/')
}
</script>

<style scoped>
.chart-page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: #f5f7fa;
}

/* 顶部栏 */
.chart-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 56px;
  padding: 0 24px;
  background: #fff;
  border-bottom: 1px solid #e5e5ea;
  flex-shrink: 0;
}

.chart-header__left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.chart-header__divider {
  color: #dcdfe6;
}

.chart-header__title {
  font-size: 15px;
  font-weight: 600;
  color: #303133;
}

.chart-header__logo {
  font-size: 16px;
  font-weight: 700;
  color: #1a1a1a;
  user-select: none;
}

/* 内容 */
.chart-content {
  flex: 1;
  overflow-y: auto;
  padding: 24px;
}

/* 错误 */
.chart-error {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
}

/* 不可图表化 */
.chart-unavailable {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 40px 0;
}

.chart-unavailable__hint {
  display: block;
  color: #909399;
  font-size: 13px;
  margin-top: 8px;
  text-align: center;
}

/* 配置面板区域 */
.chart-config-section {
  margin-bottom: 24px;
}

/* 图表区域 */
.chart-section {
  margin-bottom: 32px;
}

/* 数据明细 */
.chart-table-section {
  background: #fff;
  border-radius: 8px;
  border: 1px solid #ebeef5;
  padding: 20px;
}

.chart-table-section__header {
  margin-bottom: 16px;
}

.chart-table-section__header h4 {
  font-size: 15px;
  font-weight: 600;
  color: #303133;
  margin: 0;
}

.chart-table-pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 0 4px;
}

.chart-table-pagination__total {
  font-size: 13px;
  color: #909399;
}
</style>
