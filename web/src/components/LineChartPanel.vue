<template>
  <div class="line-panel">
    <!-- 控制栏 -->
    <div class="line-panel__controls">
      <!-- 时间范围选择器（§10.1） -->
      <div class="line-panel__selectors">
        <div class="line-panel__selector" v-if="timeRangeOptions.length > 0">
          <label class="line-panel__label">时间范围：</label>
          <el-radio-group
            v-model="currentTimeRange"
            size="small"
            @change="onControlChange"
          >
            <el-radio-button
              v-for="opt in timeRangeOptions"
              :key="opt.value"
              :value="opt.value"
            >
              {{ opt.label }}
            </el-radio-button>
          </el-radio-group>
        </div>

        <!-- 维度选择器（仅 S3，§5） -->
        <div class="line-panel__selector" v-if="isS3">
          <label class="line-panel__label">维度：</label>
          <el-select
            v-model="selectedDimensions"
            multiple
            collapse-tags
            collapse-tags-tooltip
            size="small"
            :max-collapse-tags="2"
            @change="onDimensionChange"
            class="line-panel__select line-panel__select--multi"
          >
            <el-option
              v-for="dv in meta.dimension_values"
              :key="dv"
              :label="dv"
              :value="dv"
            />
          </el-select>
        </div>

        <!-- 指标选择器（仅 S2，§6） -->
        <div class="line-panel__selector" v-if="isS2">
          <label class="line-panel__label">指标：</label>
          <template v-if="meta.metric_cols.length <= 3">
            <el-checkbox-group
              v-model="selectedMetrics"
              size="small"
              @change="onControlChange"
            >
              <el-checkbox
                v-for="mc in meta.metric_cols"
                :key="mc"
                :label="mc"
                :value="mc"
                border
                size="small"
              >
                {{ meta.metric_labels[mc] || mc }}
              </el-checkbox>
            </el-checkbox-group>
          </template>
          <template v-else>
            <el-select
              v-model="selectedMetrics"
              multiple
              collapse-tags
              collapse-tags-tooltip
              size="small"
              :max-collapse-tags="2"
              filterable
              @change="onControlChange"
              class="line-panel__select line-panel__select--multi"
            >
              <el-option
                v-for="mc in meta.metric_cols"
                :key="mc"
                :label="meta.metric_labels[mc] || mc"
                :value="mc"
              />
            </el-select>
          </template>
        </div>
      </div>

      <!-- 统计信息栏 -->
      <div class="line-panel__stats">
        <span class="line-panel__stat-item" v-if="meta.was_aggregated">
          <el-tag size="small" type="info">
            已聚合至{{ aggLabel }}
          </el-tag>
        </span>
        <span class="line-panel__stat-item">
          数据点：<strong>{{ filteredCount }}</strong> 个
        </span>
        <span class="line-panel__stat-item">
          原始：<strong>{{ meta.total_data_points }}</strong> 条
        </span>
        <span class="line-panel__stat-item" v-if="isS3">
          选中维度：<strong>{{ selectedDimensions.length }}</strong>/{{ Math.min(meta.dimension_values.length, 5) }}
        </span>
        <span class="line-panel__stat-item" v-if="isS2">
          选中指标：<strong>{{ selectedMetrics.length }}</strong>/{{ Math.min(meta.metric_cols.length, 3) }}
        </span>
      </div>
    </div>

    <!-- 图表 -->
    <div ref="chartRef" class="line-panel__chart"></div>

    <!-- 无数据提示 -->
    <div v-if="filteredCount === 0" class="line-panel__empty">
      <el-empty description="当前条件下无数据" :image-size="80" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import * as echarts from 'echarts'
import { ElMessage } from 'element-plus'
import type { LineMeta } from '@/types/api'

// ============================================================
// Props
// ============================================================

interface Props {
  /** 折线图控制元数据（来自后端） */
  lineMeta: LineMeta
  /** 初始 ECharts option */
  lineOption: Record<string, any>
}

const props = defineProps<Props>()

// ============================================================
// 内部状态
// ============================================================

const meta = computed(() => props.lineMeta)
const isS1 = computed(() => meta.value.scenario === 'S1')
const isS2 = computed(() => meta.value.scenario === 'S2')
const isS3 = computed(() => meta.value.scenario === 'S3')

/** 聚合粒度中文标签 */
const aggLabel = computed(() => {
  const map: Record<string, string> = {
    week: '周', month: '月', quarter: '季度',
  }
  return map[meta.value.aggregation_level || ''] || meta.value.aggregation_level || ''
})

// ------ 时间范围 ------

/** 时间范围选项 */
const timeRangeOptions = computed(() => {
  const opts: { label: string; value: string }[] = []
  opts.push({ label: '全部', value: 'all' })

  const raw = meta.value.raw_data
  if (raw.length > 31) {
    opts.push({ label: '最近31点', value: 'last31' })
  }
  if (raw.length > 90) {
    opts.push({ label: '最近12月', value: 'last12m' })
  }
  if (raw.length <= 3) {
    return [] // 数据太少，无需时间范围选择
  }
  return opts
})

const currentTimeRange = ref('all')

// ------ 维度选择（S3） ------

const selectedDimensions = ref<string[]>(
  meta.value.default_dimensions || meta.value.dimension_values.slice(0, 5)
)

// ------ 指标选择（S2） ------

const selectedMetrics = ref<string[]>(
  meta.value.default_metrics || meta.value.metric_cols.slice(0, 3)
)

// ============================================================
// 图表实例
// ============================================================

const chartRef = ref<HTMLElement | null>(null)
let chartInstance: echarts.ECharts | null = null

// ============================================================
// 计算属性
// ============================================================

/** 时间过滤后的数据 */
const timeFilteredData = computed(() => {
  const raw = meta.value.raw_data
  const timeCol = meta.value.time_col

  if (currentTimeRange.value === 'all' || !raw.length) {
    return raw
  }

  if (currentTimeRange.value === 'last31') {
    return raw.slice(-31)
  }

  if (currentTimeRange.value === 'last12m') {
    return raw.slice(-12)
  }

  return raw
})

/** 当前过滤后的数据点数 */
const filteredCount = computed(() => {
  const data = timeFilteredData.value
  return data.length
})

// ============================================================
// 方法
// ============================================================

/** 构建 X 轴数据 */
function buildXData(): string[] {
  const data = timeFilteredData.value
  const timeCol = meta.value.time_col
  const xData = data.map((row: any) => String(row[timeCol] ?? ''))

  // 根据数据点数精简标签
  const n = xData.length
  if (n <= 10) return xData

  // ≥11 点：精简格式
  return xData.map((label: string) => {
    const parts = String(label).replace(/\//g, '-').split('-')
    if (parts.length >= 3) {
      return `${parts[1]}-${parts[2]}`
    }
    return label
  })
}

/** 构建 ECharts series */
function buildSeries(): any[] {
  const data = timeFilteredData.value
  const colors = ['#5470C6', '#91CC75', '#FAC858', '#EE6666', '#73C0DE', '#3BA272', '#FC8452', '#9A60B4']
  const nodeCount = data.length

  if (isS3.value) {
    // S3: 每个维度值一条线
    const dimCol = meta.value.dimension_col || ''
    const metricCol = meta.value.metric_cols[0] || ''

    return selectedDimensions.value.map((dv, i) => {
      const values = data.map((row: any) => {
        if (String(row[dimCol]) === dv) {
          return Number(row[metricCol]) || 0
        }
        return null // 该时间点无此维度数据 → null（线条断开）
      })
      return {
        name: dv,
        type: 'line',
        data: values,
        connectNulls: false,
        lineStyle: { width: 2, color: colors[i % colors.length] },
        itemStyle: { color: colors[i % colors.length] },
        symbol: 'circle',
        symbolSize: 6,
        smooth: nodeCount >= 10,
        emphasis: { focus: 'series' },
      }
    })
  }

  // S2 / S1: 每个指标一条线
  return selectedMetrics.value.map((mc, i) => {
    const values = data.map((row: any) => Number(row[mc]) || 0)
    return {
      name: meta.value.metric_labels[mc] || mc,
      type: 'line',
      data: values,
      lineStyle: { width: 2, color: colors[i % colors.length] },
      itemStyle: { color: colors[i % colors.length] },
      symbol: 'circle',
      symbolSize: 6,
      smooth: nodeCount >= 10,
      emphasis: { focus: 'series' },
    }
  })
}

/** 构建 Y 轴配置 */
function buildYAxis(series: any[]): any[] {
  if (isS3.value || series.length <= 1) {
    return [{
      type: 'value',
      name: isS3.value ? (meta.value.metric_cols[0] || '数值') : '数值',
      nameTextStyle: { fontSize: 12 },
      splitLine: { lineStyle: { type: 'dashed' } },
    }]
  }

  // S2: 判断是否需要双Y轴
  const ranges = series.map((s: any) => {
    const vals = s.data.filter((v: any) => v != null)
    if (!vals.length) return 0
    return Math.max(...vals) - Math.min(...vals)
  })
  const maxRange = Math.max(...ranges, 0.001)
  const minRange = Math.min(...ranges.filter((r: number) => r > 0), maxRange)
  const useDual = minRange > 0 && maxRange / minRange >= 5

  if (!useDual) {
    return [{
      type: 'value',
      name: '数值',
      nameTextStyle: { fontSize: 12 },
      splitLine: { lineStyle: { type: 'dashed' } },
    }]
  }

  // 双Y轴：范围最大→左轴
  const leftIdx = ranges.indexOf(maxRange)
  series.forEach((s: any, i: number) => {
    s.yAxisIndex = i === leftIdx ? 0 : 1
  })

  return [
    {
      type: 'value',
      name: series[leftIdx]?.name || '数值',
      nameTextStyle: { fontSize: 12 },
      splitLine: { lineStyle: { type: 'solid' } },
    },
    {
      type: 'value',
      name: '次轴',
      nameTextStyle: { fontSize: 12 },
      splitLine: { show: false },
    },
  ]
}

/** 生成标题 */
function buildTitle(): string {
  const timeCol = meta.value.time_col
  if (isS1.value) {
    const mc = selectedMetrics.value[0]
    return `${timeCol}${mc}趋势`
  }
  if (isS2.value) {
    return `${timeCol}多指标对比`
  }
  // S3
  const mc = meta.value.metric_cols[0] || ''
  const dc = meta.value.dimension_col || ''
  return `${mc}按${dc}对比`
}

/** 构建完整 ECharts option */
function buildOption(): Record<string, any> {
  const xData = buildXData()
  const series = buildSeries()
  const nodeCount = xData.length

  // X轴标签
  const xLabel: any = { interval: 0 }
  if (nodeCount > 15) {
    xLabel.rotate = 45
  }
  if (nodeCount > 20) {
    xLabel.interval = 1
  }
  if (nodeCount > 31) {
    xLabel.interval = Math.floor(nodeCount / 31)
  }

  const option: Record<string, any> = {
    title: { text: buildTitle(), left: 'center', textStyle: { fontSize: 16 } },
    tooltip: {
      trigger: 'axis',
    },
    legend: {
      type: series.length > 5 ? 'scroll' : 'plain',
      top: 35,
      textStyle: { fontSize: 12 },
    },
    grid: {
      left: 60,
      right: series.some((s: any) => s.yAxisIndex === 1) ? 80 : 40,
      bottom: nodeCount > 20 ? 60 : 40,
      top: 80,
    },
    xAxis: {
      type: 'category',
      data: xData,
      name: meta.value.time_col,
      axisLabel: xLabel,
      boundaryGap: false,
    },
    yAxis: buildYAxis(series),
    series,
  }

  // dataZoom
  if (nodeCount > 20) {
    option.dataZoom = [{
      type: 'slider',
      show: true,
      start: 0,
      end: nodeCount > 31 ? 40 : 100,
      height: 20,
      bottom: 8,
    }]
  }

  return option
}

/** 控件变化 → 更新图表 */
function onControlChange() {
  if (!chartInstance) return
  const option = buildOption()
  chartInstance.setOption(option, true)
}

/** 维度选择变化（至少保留1个） */
function onDimensionChange(vals: string[]) {
  if (vals.length === 0) {
    ElMessage.warning('至少选择一个维度')
    nextTick(() => {
      selectedDimensions.value = meta.value.default_dimensions.slice(0, 1)
      onControlChange()
    })
    return
  }
  if (vals.length > 5) {
    ElMessage.warning('最多选择5个维度')
    selectedDimensions.value = vals.slice(0, 5)
  }
  onControlChange()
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

  // 恢复 localStorage 状态（§10.3）
  restoreState()
})

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  chartInstance?.dispose()
  chartInstance = null

  // 保存状态
  saveState()
})

// 监听 meta 变化（如配置面板触发了重新请求）
watch(
  () => props.lineMeta,
  () => {
    // 重置选中状态
    if (isS3.value) {
      selectedDimensions.value =
        props.lineMeta.default_dimensions || props.lineMeta.dimension_values.slice(0, 5)
    } else {
      selectedMetrics.value =
        props.lineMeta.default_metrics || props.lineMeta.metric_cols.slice(0, 3)
    }
    currentTimeRange.value = 'all'
    nextTick(() => {
      if (chartInstance) {
        chartInstance.setOption(buildOption(), true)
      }
    })
  }
)

// ============================================================
// 状态持久化（§10.3）
// ============================================================

function getStorageKey(): string {
  const timeCol = meta.value.time_col
  const dimCol = meta.value.dimension_col || ''
  return `chart_line_${timeCol}_${dimCol}_state`
}

function saveState() {
  try {
    const state = {
      timeRange: currentTimeRange.value,
      dimensions: selectedDimensions.value,
      metrics: selectedMetrics.value,
    }
    localStorage.setItem(getStorageKey(), JSON.stringify(state))
  } catch {
    // localStorage 不可用，忽略
  }
}

function restoreState() {
  try {
    const saved = localStorage.getItem(getStorageKey())
    if (!saved) return
    const state = JSON.parse(saved)
    if (state.timeRange) currentTimeRange.value = state.timeRange
    if (state.dimensions && state.dimensions.length > 0) {
      selectedDimensions.value = state.dimensions
    }
    if (state.metrics && state.metrics.length > 0) {
      selectedMetrics.value = state.metrics
    }
    nextTick(() => {
      if (chartInstance) {
        chartInstance.setOption(buildOption(), true)
      }
    })
  } catch {
    // 解析失败，忽略
  }
}
</script>

<style scoped>
.line-panel {
  display: flex;
  flex-direction: column;
  height: 100%;
}

/* 控制栏 */
.line-panel__controls {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 20px 0;
  border-bottom: 1px solid #ebeef5;
  background: #fafbfc;
}

.line-panel__selectors {
  display: flex;
  gap: 20px;
  flex-wrap: wrap;
  align-items: center;
}

.line-panel__selector {
  display: flex;
  align-items: center;
  gap: 8px;
}

.line-panel__label {
  font-size: 13px;
  color: #606266;
  font-weight: 500;
  white-space: nowrap;
}

.line-panel__select {
  width: 180px;
}

.line-panel__select--multi {
  width: 300px;
}

/* 统计信息栏 */
.line-panel__stats {
  display: flex;
  gap: 20px;
  flex-wrap: wrap;
  align-items: center;
  padding-bottom: 12px;
}

.line-panel__stat-item {
  font-size: 13px;
  color: #606266;
}

.line-panel__stat-item strong {
  color: #303133;
}

/* 图表 */
.line-panel__chart {
  flex: 1;
  min-height: 380px;
}

/* 空状态 */
.line-panel__empty {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 380px;
}
</style>
