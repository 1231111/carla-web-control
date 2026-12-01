<template>
  <div
    ref="dividerRef"
    class="ws-divider"
    role="separator"
    aria-orientation="vertical"
    :aria-valuenow="Math.round(modelValue)"
    :aria-valuemin="min"
    :aria-valuemax="max"
    tabindex="0"
    :aria-label="ariaLabel"
    data-testid="ws-divider"
    @pointerdown="onPointerDown"
    @keydown="onKeyDown"
  />
</template>

<script setup lang="ts">
// WsDivider — 工作站本地拖动条（P03）。
// 设计系统的 AwSplitPanel 是横向双栏 + 带内边距的面板容器，不适合“对象树 | 视口区 |
// 属性面板”三区 + 全幅视口的布局；此处用与 AwSplitPanel 相同的交互模型
// （指针拖动、←/→ 键盘微调、role=separator + aria），只做一条分隔线。
// 底部面板的纵向拖动在 BottomPanel 内单独实现（高度按 px 调整）。
// 注意：模板根节点必须是唯一的 div——模板首行若放 HTML 注释，组件会变成
// Fragment，wrapper.trigger / wrapper.element 将落在注释节点上，键盘事件收不到。
import { ref } from 'vue'

const props = withDefaults(
  defineProps<{
    /** 当前值：左侧面板宽度 %。 */
    modelValue?: number
    min?: number
    max?: number
    /** 为 true 时拖动方向取反（分隔线位于右侧面板左缘时用）。 */
    invert?: boolean
    /** 键盘单次步进（%）。 */
    step?: number
    ariaLabel?: string
  }>(),
  { modelValue: 50, min: 0, max: 100, invert: false, step: 1, ariaLabel: '拖动调整面板尺寸' },
)
const emit = defineEmits<{
  (e: 'update:modelValue', value: number): void
}>()

const dividerRef = ref<HTMLElement | null>(null)
let dragStartPos = 0
let dragStartValue = 0

function clamp(value: number): number {
  return Math.min(props.max, Math.max(props.min, value))
}
function setValue(value: number) {
  emit('update:modelValue', clamp(value))
}

function onPointerDown(event: PointerEvent) {
  event.preventDefault()
  dragStartPos = event.clientX
  dragStartValue = props.modelValue
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', onPointerUp)
}
function onPointerMove(event: PointerEvent) {
  // 以分隔线父容器（主行）的宽度为基准换算百分比。
  const parent = dividerRef.value?.parentElement
  const size = parent?.clientWidth ?? 0
  if (size <= 0) return
  const delta = ((event.clientX - dragStartPos) / size) * 100
  setValue(dragStartValue + (props.invert ? -delta : delta))
}
function onPointerUp() {
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
}
function onKeyDown(event: KeyboardEvent) {
  if (event.key === 'ArrowLeft') {
    event.preventDefault()
    setValue(props.modelValue - props.step)
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    setValue(props.modelValue + props.step)
  }
}
</script>

<style scoped>
.ws-divider {
  flex: 0 0 6px;
  background: var(--aw-color-border);
  cursor: col-resize;
  border: none;
  padding: 0;
}
.ws-divider:hover,
.ws-divider:focus-visible {
  background: var(--aw-color-primary);
  outline: none;
}
</style>
