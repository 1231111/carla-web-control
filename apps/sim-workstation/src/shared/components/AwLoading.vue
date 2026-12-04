<template>
  <div class="aw-loading" :aria-busy="loading ? 'true' : 'false'" data-testid="aw-loading">
    <slot />
    <div v-if="loading" class="aw-loading-overlay" role="status" aria-live="polite">
      <span class="aw-loading-spinner" aria-hidden="true" />
      <span class="aw-loading-text">{{ text }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
withDefaults(
  defineProps<{
    /** 是否显示加载遮罩。 */
    loading?: boolean
    /** 加载提示文字。 */
    text?: string
  }>(),
  { loading: false, text: '加载中…' },
)
</script>

<style scoped>
.aw-loading {
  position: relative;
  min-height: 0;
}
.aw-loading-overlay {
  position: absolute;
  inset: 0;
  z-index: 10;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--aw-space-sm);
  background: rgba(11, 17, 32, 0.72);
  border-radius: var(--aw-radius-md);
  color: var(--aw-color-text-primary);
  font-size: var(--aw-font-size-md);
}
.aw-loading-spinner {
  width: 28px;
  height: 28px;
  border: 3px solid var(--aw-color-border);
  border-top-color: var(--aw-color-primary);
  border-radius: 50%;
  animation: aw-loading-spin 0.9s linear infinite;
}
@keyframes aw-loading-spin {
  to {
    transform: rotate(360deg);
  }
}
.aw-loading-text {
  color: var(--aw-color-text-secondary);
}
</style>
