<template>
  <el-drawer
    v-model="visible"
    :title="title"
    :direction="safeDirection"
    :size="size"
    :show-close="showClose"
    :close-on-click-modal="false"
    :aria-label="ariaLabel || title || undefined"
    class="aw-drawer"
    data-testid="aw-drawer"
    @close="emit('close')"
    @open="emit('open')"
  >
    <slot />
    <template v-if="$slots.footer" #footer><slot name="footer" /></template>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ElDrawer } from 'element-plus'
import { fallbackIfInvalid } from './validate'

export type DrawerDirection = 'rtl' | 'ltr' | 'ttb' | 'btt'

const props = withDefaults(
  defineProps<{
    /** v-model：是否显示。 */
    modelValue?: boolean
    title?: string
    /** 弹出方向；非法值告警并回落到 rtl（右侧）。 */
    direction?: DrawerDirection
    /** 抽屉尺寸（宽度/高度，默认 30%）。 */
    size?: string | number
    showClose?: boolean
    /** 无障碍标签；不传时使用 title。 */
    ariaLabel?: string
  }>(),
  { modelValue: false, title: '', direction: 'rtl', size: '30%', showClose: true },
)

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'close'): void
  (e: 'open'): void
}>()

const safeDirection = computed(() =>
  fallbackIfInvalid('AwDrawer', 'direction', props.direction,
    ['rtl', 'ltr', 'ttb', 'btt'] as const, 'rtl'),
)

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})
</script>
