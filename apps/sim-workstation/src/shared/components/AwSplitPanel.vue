<template>
  <div ref="containerRef" class="aw-split-panel" data-testid="aw-split-panel">
    <section
      v-if="collapsed !== 'left'"
      class="aw-split-pane aw-split-pane-left"
      :style="{ flexBasis: `${leftWidth}%` }"
      :aria-label="leftTitle || '左侧面板'"
    >
      <header v-if="leftTitle || leftCollapsible" class="aw-split-pane-header">
        <span v-if="leftTitle">{{ leftTitle }}</span>
        <button
          v-if="leftCollapsible"
          type="button"
          class="aw-split-collapse"
          aria-label="折叠左侧面板"
          @click="collapse('left')"
        >
          ◂
        </button>
      </header>
      <div class="aw-split-pane-body"><slot name="left" /></div>
    </section>
    <button
      v-if="collapsed === 'left'"
      type="button"
      class="aw-split-expand"
      aria-label="展开左侧面板"
      @click="expand"
    >
      ▸
    </button>

    <div
      v-if="collapsed === null"
      ref="dividerRef"
      class="aw-split-divider"
      role="separator"
      aria-orientation="vertical"
      :aria-valuenow="Math.round(leftWidth)"
      aria-valuemin="0"
      aria-valuemax="100"
      aria-label="拖动调整左右面板宽度"
      tabindex="0"
      data-testid="aw-split-divider"
      @pointerdown="onDividerPointerDown"
      @keydown="onDividerKeyDown"
    />

    <section
      v-if="collapsed !== 'right'"
      class="aw-split-pane aw-split-pane-right"
      :aria-label="rightTitle || '右侧面板'"
    >
      <header v-if="rightTitle || rightCollapsible" class="aw-split-pane-header">
        <span v-if="rightTitle">{{ rightTitle }}</span>
        <button
          v-if="rightCollapsible"
          type="button"
          class="aw-split-collapse"
          aria-label="折叠右侧面板"
          @click="collapse('right')"
        >
          ▸
        </button>
      </header>
      <div class="aw-split-pane-body"><slot name="right" /></div>
    </section>
    <button
      v-if="collapsed === 'right'"
      type="button"
      class="aw-split-expand"
      aria-label="展开右侧面板"
      @click="expand"
    >
      ◂
    </button>
  </div>
</template>

<script setup lang="ts">
import { onUnmounted, ref } from 'vue'

type CollapsedSide = 'left' | 'right' | null

const props = withDefaults(
  defineProps<{
    /** v-model：左侧面板宽度百分比。 */
    modelValue?: number
    /** 左侧最小宽度百分比。 */
    min?: number
    /** 左侧最大宽度百分比。 */
    max?: number
    leftCollapsible?: boolean
    rightCollapsible?: boolean
    leftTitle?: string
    rightTitle?: string
  }>(),
  { modelValue: 50, min: 25, max: 75, leftCollapsible: true, rightCollapsible: true, leftTitle: '', rightTitle: '' },
)

const emit = defineEmits<{
  (e: 'update:modelValue', value: number): void
  /** 折叠状态变化；side 为被折叠的一侧，collapsed 为 true 时折叠、false 时展开。 */
  (e: 'collapse', side: 'left' | 'right', collapsed: boolean): void
}>()

const containerRef = ref<HTMLElement | null>(null)
const dividerRef = ref<HTMLElement | null>(null)
const collapsed = ref<CollapsedSide>(null)
const lastWidth = ref(props.modelValue)

const leftWidth = ref(clamp(props.modelValue))

function clamp(value: number): number {
  if (value < props.min || value > props.max) {
    console.warn(`[AwSplitPanel] 非法 modelValue=${value}（应在 ${props.min}–${props.max} 之间），已钳制。`)
  }
  return Math.min(props.max, Math.max(props.min, value))
}

function setWidth(value: number) {
  leftWidth.value = clamp(value)
  emit('update:modelValue', leftWidth.value)
}

function collapse(side: 'left' | 'right') {
  lastWidth.value = leftWidth.value
  collapsed.value = side
  emit('collapse', side, true)
}
function expand() {
  const side = collapsed.value
  collapsed.value = null
  if (side) emit('collapse', side, false)
  setWidth(lastWidth.value)
}

// ---- 拖动调整宽度 ----
let dragStartX = 0
let dragStartWidth = 0

function onDividerPointerDown(event: PointerEvent) {
  event.preventDefault()
  dragStartX = event.clientX
  dragStartWidth = leftWidth.value
  window.addEventListener('pointermove', onDividerPointerMove)
  window.addEventListener('pointerup', onDividerPointerUp)
}
function onDividerPointerMove(event: PointerEvent) {
  const container = containerRef.value
  if (!container) return
  const width = container.getBoundingClientRect().width
  if (width <= 0) return
  setWidth(dragStartWidth + ((event.clientX - dragStartX) / width) * 100)
}
function onDividerPointerUp() {
  window.removeEventListener('pointermove', onDividerPointerMove)
  window.removeEventListener('pointerup', onDividerPointerUp)
}
onUnmounted(() => {
  window.removeEventListener('pointermove', onDividerPointerMove)
  window.removeEventListener('pointerup', onDividerPointerUp)
})

// ---- 键盘调整宽度（←/→ 每次 2%） ----
function onDividerKeyDown(event: KeyboardEvent) {
  if (event.key === 'ArrowLeft') {
    event.preventDefault()
    setWidth(leftWidth.value - 2)
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    setWidth(leftWidth.value + 2)
  }
}
</script>

<style scoped>
.aw-split-panel {
  display: flex;
  min-height: 0;
  height: 100%;
  background: var(--aw-color-background);
  color: var(--aw-color-text-primary);
}
.aw-split-pane {
  display: flex;
  flex-direction: column;
  min-width: 0;
  background: var(--aw-color-panel);
}
.aw-split-pane-left {
  flex-shrink: 0;
}
.aw-split-pane-right {
  flex: 1;
}
.aw-split-pane-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--aw-space-sm) var(--aw-space-md);
  border-bottom: 1px solid var(--aw-color-border);
  font-size: var(--aw-font-size-sm);
  font-weight: var(--aw-font-weight-medium);
}
.aw-split-pane-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: var(--aw-space-md);
}
.aw-split-collapse {
  background: none;
  border: 1px solid var(--aw-color-border);
  border-radius: var(--aw-radius-sm);
  color: var(--aw-color-text-primary);
  cursor: pointer;
  padding: 0 var(--aw-space-sm);
  line-height: 1.6;
}
.aw-split-divider {
  flex: 0 0 6px;
  background: var(--aw-color-border);
  cursor: col-resize;
  border: none;
  padding: 0;
}
.aw-split-divider:hover,
.aw-split-divider:focus-visible {
  background: var(--aw-color-primary);
  outline: none;
}
.aw-split-expand {
  flex: 0 0 24px;
  background: var(--aw-color-panel-secondary);
  color: var(--aw-color-text-primary);
  border: none;
  cursor: pointer;
  font-size: var(--aw-font-size-md);
}
</style>
