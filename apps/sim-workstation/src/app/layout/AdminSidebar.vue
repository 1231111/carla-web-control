<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useAppStore } from '../stores/app'
import { useCatalogue } from '../stores/catalogue'
import { PRIMARY_NAV, activeEntry } from './nav'
import BenchIcon from './BenchIcon.vue'
import AdminStatusBar from './AdminStatusBar.vue'

const route = useRoute()
const app = useAppStore()
const catalogue = useCatalogue()
const current = computed(() => activeEntry(route.meta.module ?? ''))
</script>

<template>
  <aside class="admin-sidebar" :class="{ collapsed: app.sidebarCollapsed }" data-testid="admin-sidebar">
    <RouterLink class="brand" to="/" aria-label="自动驾驶人工智能在环测试平台">
      <span class="logo"><BenchIcon name="car" width="22" height="22" /></span>
      <strong>自动驾驶人工智能<br>在环测试平台</strong>
      <small>AI-IN-THE-LOOP TEST PLATFORM</small>
    </RouterLink>
    <nav aria-label="管理平台导航">
      <RouterLink v-for="item in PRIMARY_NAV" :key="item.name" custom :to="item.path" v-slot="{ href, navigate }">
        <a :href="href" class="nav-item" :class="{ active: item.name === current }"
          :aria-current="item.name === current ? 'page' : undefined"
          :aria-label="item.title" :title="item.title" :data-testid="'nav-' + item.name" @click="navigate">
          <BenchIcon :name="item.icon" /><span>{{ item.title }}</span>
          <small v-if="item.name === 'tasks' && catalogue.tasks.items">{{ catalogue.tasks.items.length }}</small>
        </a>
      </RouterLink>
    </nav>
    <AdminStatusBar />
  </aside>
</template>

<style scoped>
.admin-sidebar {
  width: 200px; flex: none; display: flex; flex-direction: column; min-height: 0;
  border-right: 1px solid var(--bench-line); background: #141617;
}
.brand { padding: 16px 15px 13px; border-bottom: 1px solid var(--bench-line); color: inherit;
  display: grid; grid-template-columns: auto 1fr; gap: 8px 10px; align-items: center; }
.brand strong { font-size: 13.5px; line-height: 1.45; white-space: nowrap; }
.logo { width: 34px; height: 34px; border-radius: 7px; display: grid; place-items: center; color: #0d1511; background: var(--aw-color-primary); }
.brand small { grid-column: 1/-1; font: 9px/1.5 var(--bench-mono); max-width: 144px; letter-spacing: .13em; color: var(--bench-muted); }
nav { flex: 1; padding: 12px 8px; overflow: auto; }
.nav-item { display: flex; align-items: center; gap: 10px; min-height: 42px; padding: 8px 10px; margin: 2px 0; border-radius: 6px; color: var(--aw-color-text-secondary); white-space: nowrap; }
.nav-item svg { color: var(--bench-muted); }
.nav-item:hover { background: #1e2223; color: var(--aw-color-text-primary); }
.nav-item.active { background: #232a28; color: var(--aw-color-text-primary); font-weight: 600; box-shadow: inset 2px 0 var(--aw-color-primary); }
.active svg { color: var(--aw-color-primary); }
.nav-item small { margin-left: auto; font: 11px var(--bench-mono); color: var(--bench-muted); }
.collapsed { width: 56px; }
.collapsed .brand { display: flex; padding-inline: 0; justify-content: center; }
.collapsed :is(strong, small, .nav-item span), .collapsed :deep(.admin-status-bar span) { display: none; }
.collapsed .nav-item, .collapsed :deep(.summary) { justify-content: center; }
@media (max-width: 980px) {
  .admin-sidebar:not(.collapsed) { width: 160px; }
  .brand { padding: 12px 8px; gap: 6px; }
  .brand strong { font-size: 12px; }
  .brand small, .nav-item small { display: none; }
}
@media (max-width: 720px) {
  .admin-sidebar:not(.collapsed) { width: 76px; }
  .brand { display: flex; justify-content: center; }
  .brand strong, :deep(.admin-status-bar span) { display: none; }
  .nav-item { flex-direction: column; font-size: 10px; padding: 7px 0; gap: 3px; }
  :deep(.summary) { justify-content: center; }
}
</style>
