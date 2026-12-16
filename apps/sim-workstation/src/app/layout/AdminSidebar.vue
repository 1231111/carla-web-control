<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useAppStore } from '../stores/app'
import { useCatalogue } from '../stores/catalogue'
import { PLATFORM_MODULES, getNavItem, moduleOf } from './nav'
import BenchIcon from './BenchIcon.vue'
import AdminStatusBar from './AdminStatusBar.vue'

const route = useRoute()
const app = useAppStore()
const catalogue = useCatalogue()
const currentModule = computed(() => { try { return moduleOf(route.meta.module ?? 'dashboard').id } catch { return 'simulation' } })
const currentPage = computed(() => route.meta.module ?? 'dashboard')
</script>

<template>
  <aside class="admin-sidebar" :class="{ collapsed: app.sidebarCollapsed }" data-testid="admin-sidebar">
    <RouterLink class="brand" to="/" aria-label="自动驾驶人工智能在环测试平台">
      <span class="logo"><BenchIcon name="car" width="22" height="22" /></span>
      <strong>自动驾驶人工智能<br>在环测试平台</strong>
    </RouterLink>
    <nav aria-label="平台四模块导航">
      <section v-for="mod in PLATFORM_MODULES" :key="mod.id" class="module"
        :class="{ active: mod.id === currentModule }" :data-testid="'module-' + mod.id">
        <header><span class="index">{{ mod.index }}</span><strong>{{ mod.title }}</strong></header>
        <RouterLink v-for="name in mod.children" :key="name" custom :to="getNavItem(name).path"
          v-slot="{ href, navigate }">
          <a :href="href" class="nav-item" :class="{ active: name === currentPage }"
            :aria-current="name === currentPage ? 'page' : undefined"
            :aria-label="getNavItem(name).title" :title="getNavItem(name).title"
            :data-testid="'nav-' + name" @click="navigate">
            <BenchIcon :name="getNavItem(name).icon" /><span>{{ getNavItem(name).title }}</span>
            <small v-if="name === 'tasks' && catalogue.tasks.items">{{ catalogue.tasks.items.length }}</small>
          </a>
        </RouterLink>
      </section>
    </nav>
    <AdminStatusBar />
  </aside>
</template>

<style scoped>
.admin-sidebar { width: 184px; flex: none; display: flex; flex-direction: column; min-height: 0;
  border-right: 1px solid var(--bench-edge); background: #121516; }
.brand { padding: 11px 12px 10px; border-bottom: 1px solid var(--bench-line); color: inherit;
  display: grid; grid-template-columns: auto 1fr; gap: 7px 10px; align-items: center; }
.brand strong { font-size: 13px; line-height: 1.45; white-space: nowrap; letter-spacing: .02em; }
.logo { width: 32px; height: 32px; border-radius: 4px; display: grid; place-items: center;
  color: #0d1511; background: var(--aw-color-primary); box-shadow: inset 0 0 0 1px rgb(255 255 255 / 18%); }
nav { flex: 1; padding: 6px 7px 10px; overflow: auto; }
.module { padding: 7px 3px 6px; border-bottom: 1px solid var(--bench-line); }
.module header { display: flex; align-items: center; gap: 8px; padding: 1px 7px; }
.module .index { font: 700 10.5px var(--bench-mono); color: var(--bench-faint);
  border: 1px solid var(--bench-edge); border-radius: 3px; padding: 1px 5px; }
.module.active .index { color: #0b1710; background: var(--aw-color-primary); border-color: var(--aw-color-primary); }
.module header strong { font-size: 12.5px; letter-spacing: .06em; }
.module.active { background: linear-gradient(90deg, var(--bench-accent-dim), transparent 72%);
  box-shadow: inset 2px 0 var(--aw-color-primary); }
.nav-item { display: flex; align-items: center; gap: 9px; min-height: 28px; padding: 3px 9px; font-size: 12.5px;
  margin: 1px 0; border-radius: 3px; color: var(--aw-color-text-secondary); white-space: nowrap;
  transition: background .12s, color .12s; }
.nav-item svg { color: var(--bench-faint); flex: none; }
.nav-item:hover { background: #1d2224; color: var(--aw-color-text-primary); }
.nav-item.active { background: #222a27; color: var(--aw-color-text-primary); font-weight: 600;
  box-shadow: inset 2px 0 var(--aw-color-primary); }
.active svg { color: var(--aw-color-primary); }
.nav-item small { margin-left: auto; font: 11px var(--bench-mono); color: var(--bench-muted);
  border: 1px solid var(--bench-line); border-radius: 3px; padding: 0 5px; }
.collapsed { width: 54px; }
.collapsed .brand { display: flex; padding-inline: 0; justify-content: center; }
.collapsed .module header { display: none; }
.collapsed :is(strong, small, .nav-item span), .collapsed :deep(.admin-status-bar span) { display: none; }
.collapsed .nav-item, .collapsed :deep(.summary) { justify-content: center; }
@media (max-width: 980px) {
  .admin-sidebar:not(.collapsed) { width: 158px; }
  .brand { padding: 11px 8px; gap: 6px; }
  .brand strong { font-size: 11.5px; }
  .nav-item small { display: none; }
}
@media (max-width: 720px) {
  .admin-sidebar:not(.collapsed) { width: 72px; }
  .brand { display: flex; justify-content: center; }
  .brand strong, :deep(.admin-status-bar span) { display: none; }
  .nav-item { flex-direction: column; font-size: 10px; padding: 6px 0; gap: 3px; min-height: 0; }
  :deep(.summary) { justify-content: center; }
}
</style>
