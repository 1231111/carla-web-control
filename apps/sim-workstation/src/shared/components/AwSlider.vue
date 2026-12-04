<template>
  <el-slider
    :model-value="modelValue"
    :min="min"
    :max="safeMax"
    :step="step"
    :disabled="disabled"
    :show-input="showInput"
    :aria-label="ariaLabel || undefined"
    class="aw-slider"
    data-testid="aw-slider"
    @update:model-value="onInput"
    @change="onChange"
  />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ElSlider } from 'element-plus'

const props = withDefaults(
  defineProps<{
    modelValue?: number
    min?: number
    /** 必须大于 min；否则告警并按 min + 1 处理。 */
    max?: number
    step?: number
    disabled?: boolean
    /** 是否显示输入框。 */
    showInput?: boolean
    /** 无障碍标签。 */
    ariaLabel?: string
  }>(),
  { modelValue: 0, min: 0, max: 100, step: 1, disabled: false, showInput: false },
)

const emit = defineEmits<{
  (e: 'update:modelValue', value: number): void
  (e: 'change', value: number): void
}>()

const safeMax = computed(() => {
  if (props.max > props.min) return props.max
  console.warn(`[AwSlider] 非法 max=${props.max}（必须大于 min=${props.min}），已按 ${props.min + 1} 处理。`)
  return props.min + 1
})

function onInput(value: number) {
  emit('update:modelValue', value)
}
function onChange(value: number) {
  emit('change', value)
}
</script>

<style scoped>
.aw-slider {
  --el-slider-border-radius: var(--aw-radius-md);
}
</style>
