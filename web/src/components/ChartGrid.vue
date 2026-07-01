<template>
  <div class="chart-grid">
    <div
      v-for="(chart, name) in charts"
      :key="name"
      class="chart-grid__item"
      :class="{
        'chart-grid__item--pie': chart.meta?.type === 'pie',
        'chart-grid__item--line': chart.meta?.type === 'line',
      }"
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
      <template v-else>
        <div class="chart-grid__title">{{ chart.label || CHART_NAME_MAP[name] || name }}</div>
        <div
          class="chart-grid__canvas"
          :ref="(el) => setChartRef(name, el as HTMLElement)"
        />
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch, nextTick } from 'vue'
import * as echarts from 'echarts'
import PieChartPanel from '@/components/PieChartPanel.vue'
import LineChartPanel from '@/components/LineChartPanel.vue'
import type { ChartOption } from '@/types/api'

interface Props {
  charts: Record<string, ChartOption>
}

const props = defineProps<Props>()

/** 图表类型 key → 中文名 兜底映射 */
const CHART_NAME_MAP: Record<string, string> = {
  bar: '柱形图',
  line: '折线图',
  pie: '饼图',
}

const chartInstances: Record<string, echarts.ECharts> = {}
const chartRefs: Record<string, HTMLElement> = {}

function setChartRef(name: string, el: HTMLElement | null) {
  if (el) {
    chartRefs[name] = el
  }
}

function initCharts() {
  for (const [name, chart] of Object.entries(props.charts)) {
    const el = chartRefs[name]
    if (!el) continue

    // 销毁旧实例
    if (chartInstances[name]) {
      chartInstances[name].dispose()
    }

    // 后端返回的 chart.data 是完整 ECharts option；
    // 老数据若直接是数组或裸 option，也能兼容。
    const option = chart?.data ?? chart
    const instance = echarts.init(el)
    instance.setOption(option, true)
    chartInstances[name] = instance
  }
}

function handleResize() {
  for (const instance of Object.values(chartInstances)) {
    instance.resize()
  }
}

onMounted(async () => {
  await nextTick()
  initCharts()
  window.addEventListener('resize', handleResize)
})

onUnmounted(() => {
  window.removeEventListener('resize', handleResize)
  for (const instance of Object.values(chartInstances)) {
    instance.dispose()
  }
})

// watch charts 变化（切换到不可分析数据时清理）
watch(
  () => props.charts,
  () => {
    nextTick(() => initCharts())
  }
)
</script>

<style scoped>
.chart-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(500px, 1fr));
  gap: 24px;
}

.chart-grid__item {
  background: #fff;
  border-radius: 8px;
  border: 1px solid #ebeef5;
  overflow: hidden;
}

/* 饼图容器需要更大的最小宽度来容纳右侧图例 */
.chart-grid__item--pie {
  min-width: 620px;
}

/* 折线图 v2 交互面板需要更多垂直空间 */
.chart-grid__item--line {
  min-width: 540px;
}

.chart-grid__title {
  padding: 16px 20px 0;
  font-size: 15px;
  font-weight: 600;
  color: #303133;
}

.chart-grid__canvas {
  width: 100%;
  height: 400px;
}
</style>
