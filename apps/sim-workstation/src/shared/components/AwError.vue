<template>
  <div class="aw-error" role="alert" data-testid="aw-error">
    <span class="aw-error-icon" aria-hidden="true">!</span>
    <div class="aw-error-body">
      <h3 class="aw-error-title">{{ title }}</h3>
      <p v-if="message" class="aw-error-message">{{ message }}</p>
    </div>
    <AwButton v-if="showRetry" variant="default" size="small" @click="emit('retry')">
      {{ retryText }}
    </AwButton>
  </div>
</template>

<script setup lang="ts">
import AwButton from './AwButton.vue'

withDefaults(
  defineProps<{
    /** 错误标题。 */
    title?: string
    /** 错误详情。 */
    message?: string
    /** 是否显示“重试”按钮（默认 true）。 */
    showRetry?: boolean
    retryText?: string
  }>(),
  { title: '加载失败', message: '', showRetry: true, retryText: '重试' },
)

const emit = defineEmits<{
  /** 点“重试”。 */
  (e: 'retry'): void
}>()
</script>

<style scoped>
.aw-error {
  display: flex;
  align-items: center;
  gap: var(--aw-space-md);
  padding: var(--aw-space-lg);
  background: var(--aw-color-panel);
  border: 1px solid var(--aw-color-danger);
  border-radius: var(--aw-radius-lg);
  color: var(--aw-color-text-primary);
}
.aw-error-icon {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--aw-color-danger);
  color: #fff;
  font-weight: var(--aw-font-weight-bold);
  font-size: var(--aw-font-size-lg);
}
.aw-error-body {
  flex: 1;
  min-width: 0;
}
.aw-error-title {
  margin: 0;
  font-size: var(--aw-font-size-md);
  font-weight: var(--aw-font-weight-medium);
}
.aw-error-message {
  margin: 4px 0 0;
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
  word-break: break-word;
}
</style>
