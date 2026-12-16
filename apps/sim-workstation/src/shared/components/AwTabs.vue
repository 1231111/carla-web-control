<template>
  <el-tabs
    :model-value="safeActive"
    :type="elType"
    class="aw-tabs"
    data-testid="aw-tabs"
    @update:model-value="onChange"
  >
    <el-tab-pane
      v-for="tab in tabs"
      :key="tab.name"
      :name="tab.name"
      :label="tab.label"
      :disabled="tab.disabled"
    >
      <slot :name="tab.name" />
    </el-tab-pane>
  </el-tabs>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ElTabs, ElTabPane } from 'element-plus'
import { fallbackIfInvalid } from './validate'
import type { TabItem } from './types'

export type TabsType = '' | 'card' | 'border-card'

const props = withDefaults(
  defineProps<{
    /** v-model：当前激活页签的 name。 */
    modelValue?: string
    /** 页签列表；空数组时只渲染空容器。 */
    tabs?: TabItem[]
    /** 样式类型；非法值告警并回落到默认（无边框线型）。 */
    type?: TabsType
  }>(),
  { modelValue: '', tabs: () => [], type: '' },
)

const emit = defineEmits<{
  (e: 'update:modelValue', name: string): void
  (e: 'change', name: string): void
}>()

const elType = computed(() =>
  fallbackIfInvalid('AwTabs', 'type', props.type,
    ['', 'card', 'border-card'] as const, ''),
)

/** 激活名必须在 tabs 内；非法值告警并回落到第一个可用页签。 */
const safeActive = computed(() => {
  const names = props.tabs.filter((t) => !t.disabled).map((t) => t.name)
  if (names.includes(props.modelValue)) return props.modelValue
  if (props.modelValue !== '' && props.tabs.length > 0) {
    console.warn(`[AwTabs] 非法 modelValue="${props.modelValue}"（不在 tabs 内），已回落到 "${names[0] ?? ''}"。`)
  }
  return names[0] ?? ''
})

function onChange(name: string | number) {
  emit('update:modelValue', String(name))
  emit('change', String(name))
}
</script>

<style scoped>
.aw-tabs { --el-tabs-header-height: 34px; }
.aw-tabs :deep(.el-tabs__item) { font-size: 12.5px; padding: 0 14px; }
</style>
