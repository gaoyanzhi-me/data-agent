<template>
  <div class="chart-config-panel">
    <!-- 标题 -->
    <div class="config-panel__header">
      <h4>图表配置</h4>
      <span class="config-panel__summary" v-if="summaryText">{{ summaryText }}</span>
    </div>

    <div class="config-panel__body">
      <!-- ====== X轴主维度 ====== -->
      <div class="config-row">
        <div class="config-row__label">
          <span class="config-row__label-text">X 轴（主维度）</span>
          <el-tooltip content="优先使用时间字段展示趋势" placement="top">
            <el-icon class="config-row__hint" :size="14"><InfoFilled /></el-icon>
          </el-tooltip>
        </div>
        <div class="config-row__control">
          <el-select
            :model-value="localConfig.x_axis"
            @update:model-value="onXAxisChange"
            placeholder="选择X轴维度"
            style="width: 100%"
            :disabled="xAxisOptions.length === 0"
          >
            <el-option
              v-for="opt in xAxisOptions"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
            >
              <span class="select-option">
                <span class="select-option__icon">{{ opt.icon }}</span>
                <span>{{ opt.label }}</span>
                <el-tag v-if="opt.tag" size="small" class="select-option__tag">{{ opt.tag }}</el-tag>
              </span>
            </el-option>
          </el-select>
        </div>
      </div>

      <!-- ====== 分类筛选（可选） ====== -->
      <div class="config-row">
        <div class="config-row__label">
          <span class="config-row__label-text">分类筛选</span>
          <el-tag size="small" type="info">可选</el-tag>
        </div>
        <div class="config-row__control">
          <div class="filter-row">
            <!-- 筛选维度 -->
            <el-select
              :model-value="localConfig.category_filter?.field ?? ''"
              @update:model-value="onFilterFieldChange"
              placeholder="选择维度"
              clearable
              style="width: 160px"
              :disabled="categoryOptions.length === 0"
            >
              <el-option
                v-for="opt in categoryOptions"
                :key="opt.value"
                :label="opt.label"
                :value="opt.value"
              />
            </el-select>

            <!-- 筛选值 -->
            <el-select
              v-if="localConfig.category_filter?.field"
              :model-value="localConfig.category_filter?.value ?? ''"
              @update:model-value="onFilterValueChange"
              placeholder="选择值"
              style="width: 160px"
            >
              <el-option
                v-for="val in currentFilterValues"
                :key="val"
                :label="val"
                :value="val"
              />
            </el-select>

            <!-- 清空 -->
            <el-button
              v-if="localConfig.category_filter?.field"
              text
              type="danger"
              size="small"
              @click="onClearFilter"
            >
              清空
            </el-button>
          </div>

          <!-- 互斥提示 -->
          <div v-if="categoryConflictWarning" class="config-row__warning">
            <el-icon :size="14"><WarningFilled /></el-icon>
            {{ categoryConflictWarning }}
          </div>
        </div>
      </div>

      <!-- ====== Y轴指标 ====== -->
      <div class="config-row">
        <div class="config-row__label">
          <span class="config-row__label-text">Y 轴（指标）</span>
          <el-tag
            size="small"
            :type="localConfig.y_axes.length >= 2 ? 'warning' : 'info'"
          >
            最多2个
          </el-tag>
        </div>
        <div class="config-row__control">
          <el-checkbox-group
            :model-value="localConfig.y_axes"
            @update:model-value="onYAxesChange"
            :max="2"
          >
            <el-checkbox
              v-for="opt in numericOptions"
              :key="opt.value"
              :value="opt.value"
              :label="opt.label"
            >
              <span class="y-axis-option">
                <span>{{ opt.label }}</span>
                <el-tag
                  v-if="opt.unit"
                  size="small"
                  type="info"
                  class="y-axis-option__unit"
                >
                  {{ opt.unit }}
                </el-tag>
              </span>
            </el-checkbox>
          </el-checkbox-group>

          <!-- 量纲提示 -->
          <div v-if="unitMismatchWarning" class="config-row__warning">
            <el-icon :size="14"><WarningFilled /></el-icon>
            {{ unitMismatchWarning }}
          </div>
        </div>
      </div>

      <!-- ====== 操作按钮 ====== -->
      <div class="config-row config-row--actions">
        <el-button type="primary" :icon="DataLine" @click="onGenerate" :disabled="!canGenerate">
          生成图表
        </el-button>
        <el-button @click="onReset">重置</el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { InfoFilled, WarningFilled, DataLine } from '@element-plus/icons-vue'
import type { FieldInfo, FieldMeta, CategoryFilter, ChartConfig } from '@/types/api'

// ============================================================
// Props & Emits
// ============================================================

interface Props {
  /** 字段分类元数据（后端返回） */
  fields: FieldInfo | null
  /** 当前生效的配置（后端返回的自动推断配置或上次用户配置） */
  config: ChartConfig | null
}

const props = defineProps<Props>()

const emit = defineEmits<{
  /** 用户点击"生成图表"，携带完整 ChartConfig */
  (e: 'generate', config: ChartConfig): void
}>()

// ============================================================
// 本地配置（用户交互的暂存状态）
// ============================================================

const localConfig = ref<ChartConfig>({
  x_axis: '',
  category_filter: null,
  y_axes: [],
})

/** 同步外部 config 到本地 */
watch(
  () => props.config,
  (newVal) => {
    if (newVal) {
      localConfig.value = {
        x_axis: newVal.x_axis || '',
        category_filter: newVal.category_filter
          ? { ...newVal.category_filter }
          : null,
        y_axes: [...(newVal.y_axes || [])],
      }
    }
  },
  { immediate: true }
)

// ============================================================
// 选项计算
// ============================================================

/** X轴可选项：时间字段 > 分类字段 */
const xAxisOptions = computed(() => {
  if (!props.fields) return []
  const opts: { value: string; label: string; icon: string; tag?: string }[] = []

  for (const f of props.fields.time_fields) {
    opts.push({ value: f.name, label: f.name, icon: '📅', tag: '时间' })
  }
  for (const f of props.fields.category_fields) {
    opts.push({ value: f.name, label: f.name, icon: '🏷️', tag: '分类' })
  }

  return opts
})

/** 分类筛选维度选项 */
const categoryOptions = computed(() => {
  if (!props.fields) return []
  return props.fields.category_fields.map((f) => ({
    value: f.name,
    label: f.name,
  }))
})

/** 当前选中的分类字段的所有可选值 */
const currentFilterValues = computed(() => {
  if (!props.fields || !localConfig.value.category_filter) return []
  const field = props.fields.category_fields.find(
    (f) => f.name === localConfig.value.category_filter!.field
  )
  return field?.sample_values || []
})

/** 数值字段选项（带单位） */
const numericOptions = computed(() => {
  if (!props.fields) return []
  return props.fields.numeric_fields.map((f) => ({
    value: f.name,
    label: f.name,
    unit: f.unit || null,
  }))
})

// ============================================================
// 警告信息
// ============================================================

/** 分类字段互斥提示（区域/省份等平级互斥，选区域就不能选省份） */
const categoryConflictWarning = computed(() => {
  if (!localConfig.value.category_filter) return ''
  const field = localConfig.value.category_filter.field

  // 区域与省份互斥
  if ((field.includes('区域') || field.includes('地区')) && localConfig.value.x_axis) {
    const xField = props.fields?.category_fields.find(f => f.name === localConfig.value.x_axis)
    if (xField && (xField.name.includes('省份') || xField.name.includes('省'))) {
      return '区域和省份互斥，建议清空筛选或将X轴改为非省份字段'
    }
  }
  if ((field.includes('省份') || field.includes('省')) && localConfig.value.x_axis) {
    const xField = props.fields?.category_fields.find(f => f.name === localConfig.value.x_axis)
    if (xField && (xField.name.includes('区域') || xField.name.includes('地区'))) {
      return '省份和区域互斥，建议清空筛选或将X轴改为非区域字段'
    }
  }
  return ''
})

/** 量纲不一致提示 */
const unitMismatchWarning = computed(() => {
  if (localConfig.value.y_axes.length !== 2) return ''
  if (!props.fields) return ''

  const numMap = new Map(props.fields.numeric_fields.map((f) => [f.name, f]))
  const u1 = numMap.get(localConfig.value.y_axes[0])?.unit
  const u2 = numMap.get(localConfig.value.y_axes[1])?.unit

  // 两个都有单位且不同
  if (u1 && u2 && u1 !== u2) {
    // 同属金额类不算不一致
    const moneyUnits = ['元', '万元', '亿元', '万', '亿']
    if (moneyUnits.includes(u1) && moneyUnits.includes(u2)) return ''
    return `量纲不同（${u1} vs ${u2}），将启用双Y轴，第二指标以折线图展示`
  }
  return ''
})

// ============================================================
// 配置摘要
// ============================================================

const summaryText = computed(() => {
  const parts: string[] = []
  if (localConfig.value.x_axis) {
    parts.push(`X轴=${localConfig.value.x_axis}`)
  }
  if (localConfig.value.category_filter) {
    parts.push(`筛选=${localConfig.value.category_filter.field}=${localConfig.value.category_filter.value}`)
  }
  if (localConfig.value.y_axes.length) {
    parts.push(`Y轴=${localConfig.value.y_axes.join(' + ')}`)
  }
  return parts.length ? '📌 ' + parts.join('，') : ''
})

// ============================================================
// 操作
// ============================================================

const canGenerate = computed(() => {
  return localConfig.value.x_axis !== '' && localConfig.value.y_axes.length >= 1
})

function onXAxisChange(val: string) {
  localConfig.value.x_axis = val
}

function onFilterFieldChange(val: string) {
  if (!val) {
    localConfig.value.category_filter = null
    return
  }
  // 切换维度时重置值
  localConfig.value.category_filter = { field: val, value: '' }
}

function onFilterValueChange(val: string) {
  if (localConfig.value.category_filter) {
    localConfig.value.category_filter.value = val
  }
}

function onClearFilter() {
  localConfig.value.category_filter = null
}

function onYAxesChange(vals: string[]) {
  localConfig.value.y_axes = vals
}

function onGenerate() {
  if (!canGenerate.value) return
  // 清理：如果筛选不完整，忽略
  const config: ChartConfig = {
    x_axis: localConfig.value.x_axis,
    category_filter:
      localConfig.value.category_filter?.field && localConfig.value.category_filter?.value
        ? { ...localConfig.value.category_filter }
        : null,
    y_axes: [...localConfig.value.y_axes],
  }
  emit('generate', config)
}

function onReset() {
  // 恢复到外部 config（自动推断的配置）
  if (props.config) {
    localConfig.value = {
      x_axis: props.config.x_axis || '',
      category_filter: props.config.category_filter
        ? { ...props.config.category_filter }
        : null,
      y_axes: [...(props.config.y_axes || [])],
    }
  }
}
</script>

<style scoped>
.chart-config-panel {
  background: #fff;
  border-radius: 8px;
  border: 1px solid #ebeef5;
  overflow: hidden;
}

.config-panel__header {
  display: flex;
  align-items: baseline;
  gap: 16px;
  padding: 16px 20px 12px;
  border-bottom: 1px solid #f0f0f0;
}

.config-panel__header h4 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: #303133;
  white-space: nowrap;
}

.config-panel__summary {
  font-size: 12px;
  color: #909399;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.config-panel__body {
  padding: 20px;
}

.config-row {
  display: flex;
  align-items: flex-start;
  margin-bottom: 16px;
}

.config-row:last-child {
  margin-bottom: 0;
}

.config-row--actions {
  padding-top: 16px;
  border-top: 1px solid #f0f0f0;
}

.config-row__label {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 130px;
  flex-shrink: 0;
  padding-top: 6px;
}

.config-row__label-text {
  font-size: 13px;
  font-weight: 500;
  color: #606266;
}

.config-row__hint {
  color: #c0c4cc;
  cursor: help;
}

.config-row__control {
  flex: 1;
  min-width: 0;
}

.config-row__warning {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 6px;
  font-size: 12px;
  color: #e6a23c;
}

.filter-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

/* 下拉选项内部样式 */
.select-option {
  display: flex;
  align-items: center;
  gap: 6px;
}

.select-option__icon {
  font-size: 14px;
}

.select-option__tag {
  margin-left: auto;
}

/* Y轴复选框选项 */
.y-axis-option {
  display: flex;
  align-items: center;
  gap: 6px;
}

.y-axis-option__unit {
  font-size: 11px;
}
</style>
