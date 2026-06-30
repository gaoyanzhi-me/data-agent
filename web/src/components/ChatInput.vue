<template>
  <div class="chat-input">
    <div class="chat-input__card">
      <textarea
        v-model="text"
        :disabled="disabled"
        :placeholder="placeholder"
        rows="1"
        @input="autoResize"
        @keydown.enter.exact.prevent="handleSend"
      />
      <div class="chat-input__toolbar">
        <button
          class="send-circle"
          :disabled="disabled || !text.trim()"
          @click="handleSend"
        >
          <el-icon v-if="disabled" class="is-loading"><Loading /></el-icon>
          <el-icon v-else size="18"><Top /></el-icon>
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, nextTick } from 'vue'
import { Top, Loading } from '@element-plus/icons-vue'

interface Props {
  disabled: boolean
  modelValue?: string
}

const props = withDefaults(defineProps<Props>(), {
  modelValue: '',
})

const emit = defineEmits<{
  (e: 'send', text: string): void
  (e: 'update:modelValue', value: string): void
}>()

const text = ref(props.modelValue)
const placeholder = '给 智慧数仓 发送消息'

watch(() => props.modelValue, (val) => {
  text.value = val
  nextTick(autoResize)
})

watch(text, (val) => {
  emit('update:modelValue', val)
})

function autoResize(e?: Event) {
  const target = (e?.target as HTMLTextAreaElement) || document.querySelector('.chat-input__card textarea') as HTMLTextAreaElement
  if (!target) return
  target.style.height = 'auto'
  target.style.height = Math.min(target.scrollHeight, 200) + 'px'
}

function handleSend() {
  const trimmed = text.value.trim()
  if (!trimmed || props.disabled) return
  emit('send', trimmed)
  text.value = ''
  nextTick(autoResize)
}
</script>

<style scoped>
.chat-input {
  max-width: 800px;
  margin: 0 auto;
}

.chat-input__card {
  background: #fff;
  border: 1px solid #e5e7eb;
  border-radius: 24px;
  box-shadow: 0 4px 24px rgba(0, 0, 0, 0.04);
  padding: 14px 16px 10px;
  transition: all 0.2s;
}

.chat-input__card:focus-within {
  border-color: #c7d2fe;
  box-shadow: 0 4px 24px rgba(79, 70, 229, 0.08);
}

.chat-input__card textarea {
  width: 100%;
  min-height: 28px;
  max-height: 200px;
  border: none;
  background: transparent;
  font-size: 15px;
  line-height: 1.6;
  color: #111827;
  outline: none;
  resize: none;
  font-family: inherit;
  padding: 0 4px;
}

.chat-input__card textarea::placeholder {
  color: #9ca3af;
}

.chat-input__card textarea:disabled {
  opacity: 0.6;
}

.chat-input__toolbar {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  margin-top: 8px;
}

.send-circle {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  border: none;
  background: #e5e7eb;
  color: #9ca3af;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: not-allowed;
  transition: all 0.2s;
}

.send-circle:not(:disabled) {
  background: #4f46e5;
  color: #fff;
  cursor: pointer;
  box-shadow: 0 4px 12px rgba(79, 70, 229, 0.25);
}

.send-circle:not(:disabled):hover {
  background: #4338ca;
  transform: translateY(-1px);
}
</style>
