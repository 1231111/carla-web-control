<template>
  <section
    class="aw-panel"
    :class="{ 'is-bordered': bordered }"
    role="region"
    :aria-label="ariaLabel || title || undefined"
    data-testid="aw-panel"
  >
    <header v-if="title || $slots['header-actions'] || collapsible" class="aw-panel-header">
      <div class="aw-panel-title">
        <h3 v-if="title">{{ title }}</h3>
        <p v-if="subtitle" class="aw-panel-subtitle">{{ subtitle }}</p>
      </div>
      <div class="aw-panel-actions">
        <slot name="header-actions" />
        <button
          v-if="collapsible"
          type="button"
          class="aw-panel-collapse"
          :aria-expanded="collapsed ? 'false' : 'true'"
          :aria-label="collapsed ? '展开面板' : '折叠面板'"
          @click="toggle"
        >
          {{ collapsed ? '▸' : '▾' }}
        </button>
      </div>
    </header>
    <div v-show="!collapsed" class="aw-panel-body">
      <slot />
    </div>
  </section>
</template>

<script setup lang="ts">
const props = withDefaults(
  defineProps<{
    /** 面板标题。 */
    title?: string
    /** 面板副标题。 */
    subtitle?: string
    /** 是否可折叠。 */
    collapsible?: boolean
    /** v-model：是否已折叠。 */
    collapsed?: boolean
    /** 是否显示边框（默认 true）。 */
    bordered?: boolean
    /** 无障碍标签；不传时使用 title。 */
    ariaLabel?: string
  }>(),
  { title: '', subtitle: '', collapsible: false, collapsed: false, bordered: true },
)

const emit = defineEmits<{
  (e: 'update:collapsed', value: boolean): void
}>()

function toggle() {
  emit('update:collapsed', !props.collapsed)
}
</script>

<style scoped>
.aw-panel {
  background: var(--aw-color-panel);
  border-radius: var(--aw-radius-lg);
  color: var(--aw-color-text-primary);
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.aw-panel.is-bordered {
  border: 1px solid var(--aw-color-border);
}
.aw-panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--aw-space-sm);
  padding: var(--aw-space-sm) var(--aw-space-md);
  border-bottom: 1px solid var(--aw-color-border);
}
.aw-panel-title h3 {
  margin: 0;
  font-size: var(--aw-font-size-md);
  font-weight: var(--aw-font-weight-medium);
}
.aw-panel-subtitle {
  margin: 2px 0 0;
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
}
.aw-panel-actions {
  display: flex;
  align-items: center;
  gap: var(--aw-space-sm);
}
.aw-panel-collapse {
  background: none;
  border: 1px solid var(--aw-color-border);
  border-radius: var(--aw-radius-sm);
  color: var(--aw-color-text-primary);
  cursor: pointer;
  padding: 0 var(--aw-space-sm);
  line-height: 1.6;
}
.aw-panel-body {
  padding: var(--aw-space-md);
}
</style>
