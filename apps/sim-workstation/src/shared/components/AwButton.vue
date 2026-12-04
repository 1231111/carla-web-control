<template>
  <el-button
    :type="elType"
    :size="elSize"
    :loading="loading"
    :disabled="disabled"
    :plain="plain"
    :text="text"
    :aria-label="ariaLabel || undefined"
    class="aw-button"
    data-testid="aw-button"
    @click="onClick"
  >
    <slot />
  </el-button>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ElButton } from 'element-plus'
import { fallbackIfInvalid } from './validate'
import type { ComponentSize } from './types'

export type ButtonVariant = 'primary' | 'success' | 'warning' | 'danger' | 'info' | 'default'

const props = withDefaults(
  defineProps<{
    /** 视觉变体；非法值告警并回落到 default。 */
    variant?: ButtonVariant
    /** 尺寸：small / medium / large（medium 对应 Element Plus default）。 */
    size?: ComponentSize
    /** 加载态：显示加载动画并禁用点击。 */
    loading?: boolean
    /** 禁用态。 */
    disabled?: boolean
    /** 朴素按钮（浅底色 + 彩色边框/文字）。 */
    plain?: boolean
    /** 文字按钮（无边框、无底色）。 */
    text?: boolean
    /** 无障碍标签；不传时使用按钮文字。 */
    ariaLabel?: string
  }>(),
  { variant: 'default', size: 'medium', loading: false, disabled: false, plain: false, text: false },
)

const emit = defineEmits<{
  /** 点击事件；loading 或 disabled 时不触发。 */
  (e: 'click', event: MouseEvent): void
}>()

const elType = computed(() =>
  fallbackIfInvalid('AwButton', 'variant', props.variant,
    ['primary', 'success', 'warning', 'danger', 'info', 'default'] as const, 'default'),
)
const elSize = computed(() =>
  props.size === 'small' ? 'small' : props.size === 'large' ? 'large' : 'default',
)

function onClick(event: MouseEvent) {
  if (props.loading || props.disabled) return
  emit('click', event)
}
</script>

<style scoped>
.aw-button {
  border-radius: var(--aw-radius-md);
  font-size: var(--aw-font-size-md);
}
</style>
