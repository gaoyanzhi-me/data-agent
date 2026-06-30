<template>
  <div class="chat-input">
    <div class="chat-input__inner">
      <el-input
        v-model="text"
        type="textarea"
        :rows="2"
        placeholder="输入自然语言查询，例如：上月华东区 GMV 是多少？"
        :disabled="disabled"
        resize="none"
        @keydown.enter.exact.prevent="handleSend"
      />
      <div class="chat-input__actions">
        <el-button
          v-if="showChartBtn"
          class="chart-btn"
          :icon="TrendCharts"
          @click="$emit('chart')"
        >
          图表分析
        </el-button>
        <el-button
          type="primary"
          :icon="Promotion"
          :loading="disabled"
          :disabled="!text.trim()"
          @click="handleSend"
        >
          发送
        </el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { Promotion, TrendCharts } from '@element-plus/icons-vue'

interface Props {
  disabled: boolean
  showChartBtn: boolean
  modelValue?: string
}

const props = withDefaults(defineProps<Props>(), {
  modelValue: '',
})

const emit = defineEmits<{
  (e: 'send', text: string): void
  (e: 'chart'): void
  (e: 'update:modelValue', value: string): void
}>()

const text = ref(props.modelValue)

watch(() => props.modelValue, (val) => {
  text.value = val
})

watch(text, (val) => {
  emit('update:modelValue', val)
})

function handleSend() {
  const trimmed = text.value.trim()
  if (!trimmed || props.disabled) return
  emit('send', trimmed)
  text.value = ''
}
</script>

<style scoped>
.chat-input {
  background: #fff;
  border-top: 1px solid #e5e5ea;
  padding: 16px 24px;
}

.chat-input__inner {
  max-width: 768px;
  margin: 0 auto;
}

:deep(.el-textarea__inner) {
  border-radius: 12px;
  background: #f7f7f8;
  border: 1px solid transparent;
  font-size: 14px;
  line-height: 1.6;
  transition: border-color 0.2s;
}

:deep(.el-textarea__inner:focus) {
  border-color: #409eff;
  background: #fff;
}

.chat-input__actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 10px;
}

.chart-btn {
  border-color: #e5e5ea;
}
</style>
