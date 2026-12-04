<template>
  <div
    v-show="modelValue"
    class="aw-context-menu"
    role="menu"
    :style="{ left: `${safeX}px`, top: `${safeY}px` }"
    data-testid="aw-context-menu"
    @keydown.esc="close"
  >
    <button
      v-for="item in items"
      :key="item.key"
      type="button"
      role="menuitem"
      class="aw-context-menu-item"
      :class="{ 'is-danger': item.danger }"
      :disabled="item.disabled"
      :aria-disabled="item.disabled ? 'true' : undefined"
      @click="onSelect(item)"
    >
      {{ item.label }}
    </button>
    <div v-if="items.length === 0" class="aw-context-menu-empty">无可用操作</div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import type { MenuItem } from './types'

const props = withDefaults(
  defineProps<{
    /** v-model：是否显示。 */
    modelValue?: boolean
    /** 菜单左上角 x（视口坐标）。 */
    x?: number
    /** 菜单左上角 y（视口坐标）。 */
    y?: number
    /** 菜单项；空数组时显示“无可用操作”。 */
    items?: MenuItem[]
  }>(),
  { modelValue: false, x: 0, y: 0, items: () => [] },
)

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  /** 选择菜单项，payload 为所选项的 key。 */
  (e: 'select', key: string): void
}>()

const menuEl = ref<HTMLElement | null>(null)
/** 钳制后的位置：菜单超出视口时向内收（jsdom 下 rect 为 0 时不钳制）。 */
const safeX = ref(props.x)
const safeY = ref(props.y)

watch(
  () => props.modelValue,
  (visible) => {
    if (!visible) return
    safeX.value = props.x
    safeY.value = props.y
    void nextTick(() => {
      const el = document.querySelector<HTMLElement>('[data-testid="aw-context-menu"]')
      if (!el) return
      const rect = el.getBoundingClientRect()
      if (rect.width > 0) {
        safeX.value = Math.max(0, Math.min(props.x, window.innerWidth - rect.width))
      }
      if (rect.height > 0) {
        safeY.value = Math.max(0, Math.min(props.y, window.innerHeight - rect.height))
      }
    })
  },
  { immediate: true },
)

function close() {
  emit('update:modelValue', false)
}
function onSelect(item: MenuItem) {
  if (item.disabled) return
  emit('select', item.key)
  close()
}
function onOutsidePointerDown(event: PointerEvent) {
  const el = document.querySelector<HTMLElement>('[data-testid="aw-context-menu"]')
  if (el && !el.contains(event.target as Node)) close()
}
function onKeyDown(event: KeyboardEvent) {
  if (event.key === 'Escape') close()
}

watch(
  () => props.modelValue,
  (visible) => {
    if (visible) {
      document.addEventListener('pointerdown', onOutsidePointerDown)
      document.addEventListener('keydown', onKeyDown)
    } else {
      document.removeEventListener('pointerdown', onOutsidePointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  },
  { immediate: true },
)
onUnmounted(() => {
  document.removeEventListener('pointerdown', onOutsidePointerDown)
  document.removeEventListener('keydown', onKeyDown)
})
</script>

<style scoped>
.aw-context-menu {
  position: fixed;
  z-index: 3000;
  min-width: 160px;
  padding: var(--aw-space-xs);
  background: var(--aw-color-panel-secondary);
  border: 1px solid var(--aw-color-border);
  border-radius: var(--aw-radius-md);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5);
  display: flex;
  flex-direction: column;
}
.aw-context-menu-item {
  display: flex;
  align-items: center;
  padding: var(--aw-space-sm) var(--aw-space-md);
  background: none;
  border: none;
  border-radius: var(--aw-radius-sm);
  color: var(--aw-color-text-primary);
  font-size: var(--aw-font-size-md);
  text-align: left;
  cursor: pointer;
}
.aw-context-menu-item:hover:not(:disabled) {
  background: var(--aw-color-panel);
}
.aw-context-menu-item:disabled {
  color: var(--aw-color-text-secondary);
  opacity: 0.5;
  cursor: not-allowed;
}
.aw-context-menu-item.is-danger {
  color: var(--aw-color-danger);
}
.aw-context-menu-empty {
  padding: var(--aw-space-sm) var(--aw-space-md);
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
}
</style>
