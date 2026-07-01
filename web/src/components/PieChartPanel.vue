<template>
  <div class="pie-panel">
    <!-- 控制栏 -->
    <div class="pie-panel__controls">
      <div class="pie-panel__selectors">
        <!-- 时间下拉（time_series_pie） -->
        <div class="pie-panel__selector" v-if="isTimeSeries">
          <label class="pie-panel__label">时间：</label>
          <el-select
            v-model="currentTime"
            size="small"
            @change="onControlChange"
            class="pie-panel__select"
          >
            <el-option
              v-for="t in meta.time_values"
              :key="t"
              :label="t"
              :value="t"
            />
          </el-select>
        </div>

        <!-- 维度下拉（value_selector_pie） -->
        <div class="pie-panel__selector" v-if="isValueSelector">
          <label class="pie-panel__label">维度：</label>
          <el-select
            v-model="currentDimension"
            size="small"
            @change="onControlChange"
            class="pie-panel__select"
          >
            <el-option
              v-for="vc in meta.value_cols"
              :key="vc"
              :label="vc"
              :value="vc"
            />
          </el-select>
        </div>
      </div>

      <!-- 统计信息栏 -->
      <div class="pie-panel__stats">
        <span class="pie-panel__stat-item" v-if="isTimeSeries">
          📅 {{ currentTime }}
        </span>
        <span class="pie-panel__stat-item">
          总计：<strong>{{ formatNumber(stats.total) }}</strong>
        </span>
        <span class="pie-panel__stat-item">
          类别：<strong>{{ stats.count }}</strong> 个
        </span>
        <span class="pie-panel__stat-item" v-if="stats.maxName">
          最高：<strong>{{ stats.maxName }}</strong>（{{ formatNumber(stats.maxValue) }}）
        </span>
      </div>
    </div>

    <!-- 图表 -->
    <div ref="chartRef" class="pie-panel__chart"></div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import * as echarts from 'echarts'
import type { PieMeta, PieDataItem } from '@/types/api'

// ============================================================
// Props
// ============================================================

interface Props {
  /** 饼图控制元数据（来自后端） */
  pieMeta: PieMeta
  /** 初始 ECharts option（默认时间/维度的数据） */
  pieOption: Record<string, any>
}

const props = defineProps<Props>()

// ============================================================
// 内部状态
// ============================================================

const meta = computed(() => props.pieMeta)
const isTimeSeries = computed(() => meta.value.mode === 'time_series_pie')
const isValueSelector = computed(() => meta.value.mode === 'value_selector_pie')
const isSingle = computed(() => meta.value.mode === 'single_pie')

/** 当前选中的时间点 */
const currentTime = ref<string>(
  meta.value.default_time || meta.value.time_values?.[0] || ''
)

/** 当前选中的数值维度 */
const currentDimension = ref<string>(
  meta.value.default_col || meta.value.value_cols?.[0] || ''
)

// ============================================================
// 图表实例
// ============================================================

const chartRef = ref<HTMLElement | null>(null)
let chartInstance: echarts.ECharts | null = null

// ============================================================
// 计算属性
// ============================================================

/** 当前生效的饼图数据 */
const currentData = computed<PieDataItem[]>(() => {
  if (isTimeSeries.value) {
    return meta.value.time_data?.[currentTime.value] || []
  }
  if (isValueSelector.value) {
    return meta.value.value_data?.[currentDimension.value] || []
  }
  // single_pie
  return meta.value.data || []
})

/** 统计信息 */
const stats = computed(() => {
  const data = currentData.value
  const total = data.reduce((sum, item) => sum + (item.value || 0), 0)
  let maxItem: PieDataItem | null = null
  for (const item of data) {
    if (!maxItem || item.value > maxItem.value) {
      maxItem = item
    }
  }
  return {
    total,
    count: data.length,
    maxName: maxItem?.name || '',
    maxValue: maxItem?.value || 0,
  }
})

/** 当前图表标题 */
const currentTitle = computed(() => {
  if (isTimeSeries.value) {
    return `${currentTime.value} 各${meta.value.category_col || ''}${meta.value.value_col || ''}占比`
  }
  if (isValueSelector.value) {
    return `各${meta.value.category_col || ''}${currentDimension.value}占比`
  }
  return `${meta.value.value_col || ''}按${meta.value.category_col || ''}分布`
})

/** 当前图例数据 */
const currentLegend = computed(() => currentData.value.map((d) => d.name))

// ============================================================
// 方法
// ============================================================

/** 格式化数字（千分位） */
function formatNumber(num: number): string {
  if (Number.isInteger(num)) {
    return num.toLocaleString()
  }
  return num.toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 2 })
}

/** 构建更新后的 ECharts option */
function buildOption(): Record<string, any> {
  const option = { ...props.pieOption }

  // 更新标题
  option.title = {
    ...option.title,
    text: currentTitle.value,
    subtext: isTimeSeries.value
      ? `切换时间查看不同周期  |  总计: ${formatNumber(stats.value.total)}  |  共${stats.value.count}个类别`
      : isValueSelector.value
        ? `切换维度查看不同指标  |  总计: ${formatNumber(stats.value.total)}  |  共${stats.value.count}个类别`
        : `总计: ${formatNumber(stats.value.total)}  |  共${stats.value.count}个类别`,
  }

  // 更新 series
  if (option.series && option.series[0]) {
    const valueCol = isTimeSeries.value
      ? meta.value.value_col
      : isValueSelector.value
        ? currentDimension.value
        : meta.value.value_col

    option.series[0] = {
      ...option.series[0],
      name: valueCol,
      data: currentData.value,
    }
  }

  // 更新图例
  if (option.legend) {
    option.legend = {
      ...option.legend,
      data: currentLegend.value,
    }
  }

  return option
}

/** 控件变化时更新图表 */
function onControlChange() {
  if (!chartInstance) return
  const option = buildOption()
  chartInstance.setOption(option, true)
}

// ============================================================
// 生命周期
// ============================================================

function handleResize() {
  chartInstance?.resize()
}

onMounted(async () => {
  await nextTick()
  if (chartRef.value) {
    chartInstance = echarts.init(chartRef.value)
    chartInstance.setOption(buildOption(), true)
  }
  window.addEventListener('resize', handleResize)
})

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  chartInstance?.dispose()
  chartInstance = null
})

// 监听 meta 变化（如配置面板触发了重新请求）
watch(
  () => props.pieMeta,
  () => {
    // 重置当前选中状态
    if (isTimeSeries.value) {
      currentTime.value =
        props.pieMeta.default_time || props.pieMeta.time_values?.[0] || ''
    } else if (isValueSelector.value) {
      currentDimension.value =
        props.pieMeta.default_col || props.pieMeta.value_cols?.[0] || ''
    }
    nextTick(() => {
      if (chartInstance) {
        chartInstance.setOption(buildOption(), true)
      }
    })
  }
)
</script>

<style scoped>
.pie-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
}

/* 控制栏 */
.pie-panel__controls {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px 20px 0;
  border-bottom: 1px solid #ebeef5;
  background: #fafbfc;
}

.pie-panel__selectors {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
}

.pie-panel__selector {
  display: flex;
  align-items: center;
  gap: 8px;
}

.pie-panel__label {
  font-size: 13px;
  color: #606266;
  font-weight: 500;
  white-space: nowrap;
}

.pie-panel__select {
  width: 180px;
}

/* 统计信息栏 */
.pie-panel__stats {
  display: flex;
  gap: 20px;
  flex-wrap: wrap;
  padding-bottom: 12px;
}

.pie-panel__stat-item {
  font-size: 13px;
  color: #606266;
}

.pie-panel__stat-item strong {
  color: #303133;
}

/* 图表 */
.pie-panel__chart {
  flex: 1;
  min-height: 380px;
}
</style>
