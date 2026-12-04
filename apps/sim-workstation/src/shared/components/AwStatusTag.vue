<template>
  <el-tag
    :type="elType"
    :size="elSize"
    :closable="closable"
    class="aw-status-tag"
    data-testid="aw-status-tag"
    @close="emit('close')"
  >
    <slot>{{ label }}</slot>
  </el-tag>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ElTag } from 'element-plus'
import { fallbackIfInvalid } from './validate'
import type { ComponentSize, StatusKind } from './types'

const props = withDefaults(
  defineProps<{
    /** 状态种类；非法值告警并回落到 default。 */
    status?: StatusKind
    /** 标签文字；插槽优先于 label。 */
    label?: string
    size?: ComponentSize
    /** 是否可关闭（显示 X，点后触发 close）。 */
    closable?: boolean
  }>(),
  { status: 'default', label: '', size: 'small', closable: false },
)

const emit = defineEmits<{
  (e: 'close'): void
}>()

if (!props.label) {
  console.warn('[AwStatusTag] label 为空且无默认插槽，标签将渲染为空。')
}

const elType = computed(() => {
  const status = fallbackIfInvalid('AwStatusTag', 'status', props.status,
    ['default', 'primary', 'success', 'warning', 'danger', 'info'] as const, 'default')
  return status === 'default' ? 'primary' : status
})
const elSize = computed(() =>
  props.size === 'small' ? 'small' : props.size === 'large' ? 'large' : 'default',
)
</script>

<style scoped>
.aw-status-tag {
  border-radius: var(--aw-radius-sm);
  font-size: var(--aw-font-size-sm);
}
</style>
