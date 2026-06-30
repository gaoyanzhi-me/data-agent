<template>
  <div class="chart-grid">
    <div
      v-for="(chart, name) in charts"
      :key="name"
      class="chart-grid__item"
    >
      <div class="chart-grid__title">{{ name }}</div>
      <div
        class="chart-grid__canvas"
        :ref="(el) => setChartRef(name, el as HTMLElement)"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch, nextTick } from 'vue'
import * as echarts from 'echarts'

interface Props {
  charts: Record<string, any>
}

const props = defineProps<Props>()

const chartInstances: Record<string, echarts.ECharts> = {}
const chartRefs: Record<string, HTMLElement> = {}

function setChartRef(name: string, el: HTMLElement | null) {
  if (el) {
    chartRefs[name] = el
  }
}

function initCharts() {
  for (const [name, option] of Object.entries(props.charts)) {
    const el = chartRefs[name]
    if (!el) continue

    // 销毁旧实例
    if (chartInstances[name]) {
      chartInstances[name].dispose()
    }

    const instance = echarts.init(el)
    instance.setOption(option)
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
