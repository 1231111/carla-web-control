<template>
  <el-input
    :model-value="modelValue"
    :placeholder="placeholder"
    :disabled="disabled"
    :clearable="clearable"
    :type="elType"
    :size="elSize"
    :maxlength="maxlength ?? undefined"
    :show-password="type === 'password'"
    :aria-label="ariaLabel || placeholder || undefined"
    class="aw-input"
    data-testid="aw-input"
    @update:model-value="onInput"
    @change="onChange"
    @focus="emit('focus', $event)"
    @blur="emit('blur', $event)"
    @clear="emit('clear')"
    @keydown.enter="emit('enter')"
  >
    <template v-if="$slots.prefix" #prefix><slot name="prefix" /></template>
    <template v-if="$slots.suffix" #suffix><slot name="suffix" /></template>
  </el-input>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ElInput } from 'element-plus'
import { fallbackIfInvalid } from './validate'
import type { ComponentSize } from './types'

export type InputType = 'text' | 'password' | 'number' | 'textarea'

const props = withDefaults(
  defineProps<{
    modelValue?: string | number
    placeholder?: string
    disabled?: boolean
    /** 是否可清空（默认 true）。 */
    clearable?: boolean
    /** 输入类型；非法值告警并回落到 text。 */
    type?: InputType
    size?: ComponentSize
    /** 最大长度；不传为不限制。 */
    maxlength?: number
    /** 无障碍标签；不传时使用 placeholder。 */
    ariaLabel?: string
  }>(),
  { modelValue: '', placeholder: '', disabled: false, clearable: true, type: 'text', size: 'medium' },
)

const emit = defineEmits<{
  (e: 'update:modelValue', value: string | number): void
  (e: 'change', value: string | number): void
  (e: 'focus', event: FocusEvent): void
  (e: 'blur', event: FocusEvent): void
  (e: 'clear'): void
  (e: 'enter'): void
}>()

const elType = computed(() =>
  fallbackIfInvalid('AwInput', 'type', props.type,
    ['text', 'password', 'number', 'textarea'] as const, 'text'),
)
const elSize = computed(() =>
  props.size === 'small' ? 'small' : props.size === 'large' ? 'large' : 'default',
)

function onInput(value: string | number) {
  emit('update:modelValue', value)
}
function onChange(value: string | number) {
  emit('change', value)
}
</script>

<style scoped>
.aw-input {
  --el-input-border-radius: var(--aw-radius-md);
  font-size: var(--aw-font-size-md);
}
</style>
