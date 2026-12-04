<template>
  <el-select
    :model-value="modelValue"
    :placeholder="placeholder"
    :disabled="disabled"
    :clearable="clearable"
    :size="elSize"
    :aria-label="ariaLabel || placeholder || undefined"
    class="aw-select"
    data-testid="aw-select"
    @update:model-value="onChange"
    @focus="emit('focus', $event)"
    @blur="emit('blur', $event)"
    @clear="emit('clear')"
  >
    <el-option
      v-for="opt in options"
      :key="String(opt.value)"
      :label="opt.label"
      :value="opt.value"
      :disabled="opt.disabled"
    />
  </el-select>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ElSelect, ElOption } from 'element-plus'
import type { ComponentSize, OptionItem } from './types'

const props = withDefaults(
  defineProps<{
    modelValue?: string | number | null
    /** 选项列表；空数组时下拉显示“无数据”。 */
    options?: OptionItem[]
    placeholder?: string
    disabled?: boolean
    /** 是否可清空（默认 true）。 */
    clearable?: boolean
    size?: ComponentSize
    /** 无障碍标签；不传时使用 placeholder。 */
    ariaLabel?: string
  }>(),
  { modelValue: null, options: () => [], placeholder: '请选择', disabled: false, clearable: true, size: 'medium' },
)

const emit = defineEmits<{
  (e: 'update:modelValue', value: string | number | null): void
  (e: 'change', value: string | number | null): void
  (e: 'focus', event: FocusEvent): void
  (e: 'blur', event: FocusEvent): void
  (e: 'clear'): void
}>()

const elSize = computed(() =>
  props.size === 'small' ? 'small' : props.size === 'large' ? 'large' : 'default',
)

function onChange(value: string | number | null) {
  emit('update:modelValue', value)
  emit('change', value)
}
</script>

<style scoped>
.aw-select {
  --el-border-radius-base: var(--aw-radius-md);
  font-size: var(--aw-font-size-md);
}
</style>
