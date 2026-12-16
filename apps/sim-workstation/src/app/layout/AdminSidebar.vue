<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { useAppStore } from '../stores/app'
import { useCatalogue } from '../stores/catalogue'
import { PLATFORM_MODULES, getNavItem, menuParent, moduleOf } from './nav'
import BenchIcon from './BenchIcon.vue'
import AdminStatusBar from './AdminStatusBar.vue'

const route = useRoute()
const app = useAppStore()
const catalogue = useCatalogue()
const currentModule = computed(() => { try { return moduleOf(route.meta.module ?? 'dashboard').id } catch { return 'run' } })
const currentPage = computed(() => menuParent(route.meta.module ?? 'dashboard'))
// 系统组默认折叠，菜单先呈现测试流程；用户展开/收起的选择会被记住。
const storedCollapsed = localStorage.getItem('aw-menu-collapsed')
const collapsedModules = ref<Set<string>>(new Set(
  storedCollapsed === null ? ['system'] : JSON.parse(storedCollapsed)))
function toggleModule(id: string) {
  const next = new Set(collapsedModules.value)
  next.has(id) ? next.delete(id) : next.add(id)
  collapsedModules.value = next
  localStorage.setItem('aw-menu-collapsed', JSON.stringify([...next]))
}
const isOpen = (id: string) => id === currentModule.value || !collapsedModules.value.has(id)
</script>

<template>
  <aside class="admin-sidebar" :class="{ collapsed: app.sidebarCollapsed }" data-testid="admin-sidebar">
    <RouterLink class="brand" to="/" aria-label="自动驾驶人工智能在环测试平台">
      <span class="logo">
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <circle cx="12" cy="12" r="9.2" stroke="currentColor" stroke-width="1.3" stroke-dasharray="3.2 2.4" opacity=".65"/>
          <path d="M5.5 15.2 7.2 10.6q.4-1.6 2.3-1.6h5q1.9 0 2.3 1.6l1.7 4.6v2.3h-1.7v-1.6H7.2v1.6H5.5Z" fill="currentColor"/>
          <circle cx="8.4" cy="14.6" r="1" fill="#0c1410"/><circle cx="15.6" cy="14.6" r="1" fill="#0c1410"/>
        </svg>
      </span>
      <span class="brand-text">
        <strong>自动驾驶人工智能<br>在环测试平台</strong>
        <small>AW-HIL · TEST PLATFORM</small>
      </span>
    </RouterLink>
    <nav aria-label="按测试流程导航">
      <section v-for="mod in PLATFORM_MODULES" :key="mod.id" class="module"
        :class="{ active: mod.id === currentModule }" :data-testid="'module-' + mod.id">
        <header><button type="button" class="module-toggle" :aria-expanded="isOpen(mod.id)"
          :data-testid="'module-toggle-' + mod.id" @click="toggleModule(mod.id)">
          <span class="index">{{ mod.index }}</span><strong>{{ mod.title }}</strong>
          <span class="rule" aria-hidden="true"></span>
          <span class="chevron" :class="{ open: isOpen(mod.id) }">
            <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="m9 5 7 7-7 7"/></svg>
          </span></button></header>
        <div v-if="isOpen(mod.id)" class="items">
          <RouterLink v-for="(name, i) in mod.children" :key="name" custom :to="getNavItem(name).path"
            v-slot="{ href, navigate }">
            <a :href="href" class="nav-item" :class="{ active: name === currentPage }"
              :aria-current="name === currentPage ? 'page' : undefined"
              :aria-label="getNavItem(name).title" :title="getNavItem(name).title"
              :data-testid="'nav-' + name" :style="{ '--i': i }" @click="navigate">
              <span class="icon-tile"><BenchIcon :name="getNavItem(name).icon" /></span>
              <span class="label">{{ getNavItem(name).title }}</span>
              <small v-if="name === 'tasks' && catalogue.tasks.items">{{ catalogue.tasks.items.length }}</small>
            </a>
          </RouterLink>
        </div>
      </section>
    </nav>
    <AdminStatusBar />
  </aside>
</template>

<style scoped>
/* 菜单与右侧引擎区域同一磨砂画布：无面板底、无阴影块，文字直接排在画布上 */
.admin-sidebar { position: absolute; left: 14px; top: 8px; bottom: 8px; z-index: 50;
  width: 212px; display: flex; flex-direction: column; min-height: 0; overflow: hidden;
  background: transparent;
  transition: width .24s cubic-bezier(.4,0,.2,1); }
.brand { padding: 14px 14px 13px; color: inherit;
  display: grid; grid-template-columns: auto 1fr; gap: 11px; align-items: center; text-decoration: none; }
.brand-text { display: grid; gap: 3px; min-width: 0; }
.brand strong { font-size: 13px; line-height: 1.4; white-space: nowrap; letter-spacing: .04em; color: var(--aw-color-text-primary); }
.brand small { font: 600 8px var(--bench-mono); letter-spacing: .13em; color: var(--bench-faint); white-space: nowrap; }
.logo { width: 38px; height: 38px; border-radius: 9px; display: grid; place-items: center;
  color: #0c1410; background: linear-gradient(145deg, #4fe39a, #22b96e);
  box-shadow: 0 4px 14px rgb(53 208 127 / 28%), inset 0 1px 0 rgb(255 255 255 / 35%); }
nav { flex: 1; padding: 8px 9px 12px; overflow: auto; scrollbar-width: thin; scrollbar-color: #2c3438 transparent; }
nav::-webkit-scrollbar { width: 5px; }
nav::-webkit-scrollbar-thumb { background: #2c3438; border-radius: 3px; }
.module { padding: 10px 2px 4px; }
.module + .module { margin-top: 6px; }
.module-toggle { display: flex; align-items: center; gap: 8px; width: 100%; padding: 3px 6px 7px;
  background: none; color: inherit; cursor: pointer; text-align: left; }
.module .index { font: 700 9.5px var(--bench-mono); letter-spacing: .08em; color: var(--bench-faint); transition: color .18s; }
.module.active .index { color: var(--aw-color-primary); }
.module header strong { font-size: 11px; font-weight: 650; letter-spacing: .2em; color: var(--bench-muted); white-space: nowrap; transition: color .15s; }
.module.active header strong { color: var(--aw-color-text-primary); }
.module-toggle:hover strong { color: var(--aw-color-text-primary); }
.rule { flex: 1; }
.chevron { display: grid; place-items: center; color: var(--bench-faint); transition: transform .2s cubic-bezier(.4,0,.2,1); }
.chevron.open { transform: rotate(90deg); }
.items { display: grid; gap: 2px; }
.nav-item { position: relative; display: flex; align-items: center; gap: 10px; min-height: 33px; padding: 4px 9px 4px 7px;
  font-size: 13px; border-radius: 7px; color: var(--aw-color-text-secondary); white-space: nowrap; text-decoration: none;
  animation: nav-in .24s cubic-bezier(.4,0,.2,1) both; animation-delay: calc(var(--i, 0) * 24ms);
  transition: background .15s cubic-bezier(.4,0,.2,1), color .15s, transform .15s cubic-bezier(.4,0,.2,1), box-shadow .15s; }
@keyframes nav-in { from { opacity: 0; transform: translateX(-6px); } to { opacity: 1; transform: none; } }
.nav-item::before { content: ''; position: absolute; left: -2px; top: 7px; bottom: 7px; width: 2.5px; border-radius: 2px;
  background: var(--aw-color-primary); box-shadow: 0 0 8px rgb(53 208 127 / 70%);
  transform: scaleY(0); transform-origin: center; transition: transform .22s cubic-bezier(.4,0,.2,1); }
.nav-item.active::before { transform: scaleY(1); }
.icon-tile { width: 22px; height: 22px; flex: none; display: grid; place-items: center;
  color: var(--bench-muted); transition: color .15s; }
.nav-item:hover { color: var(--aw-color-text-primary); transform: translateX(2px); }
.nav-item:hover .icon-tile { color: var(--aw-color-text-primary); }
.nav-item:active { transform: scale(.98); }
.nav-item.active { color: #fff; font-weight: 650; }
.nav-item.active .icon-tile { color: var(--aw-color-primary); }
.nav-item small { margin-left: auto; font: 600 10.5px var(--bench-mono); color: var(--bench-muted); line-height: 16px; }
.admin-sidebar :deep(.admin-status-bar) { margin: 6px 12px 10px; padding: 0; background: transparent; }
@media (prefers-reduced-motion: reduce) {
  .admin-sidebar, .chevron, .nav-item, .nav-item::before, .icon-tile { transition: none; }
  .nav-item { animation: none; }
  .nav-item:hover, .nav-item:active { transform: none; }
}
/* 折叠为图标轨，悬停浮出展开覆盖内容，不挤压右侧 */
.collapsed { width: 64px; }
.collapsed:hover { width: 212px; border-radius: 18px;
  background: linear-gradient(180deg, rgb(42 52 57 / 55%), rgb(22 28 31 / 62%));
  -webkit-backdrop-filter: blur(20px) saturate(1.5); backdrop-filter: blur(20px) saturate(1.5);
  box-shadow: var(--glass-highlight), 0 28px 64px rgb(0 0 0 / 60%); }
.collapsed .brand { display: flex; padding-inline: 0; justify-content: center; }
.collapsed .brand-text, .collapsed .module header, .collapsed .label, .collapsed .nav-item small,
.collapsed :deep(.admin-status-bar span) { display: none; }
.collapsed .nav-item { justify-content: center; padding-inline: 4px; }
.collapsed :deep(.summary) { justify-content: center; }
.collapsed:hover .brand { display: grid; padding-inline: 14px; justify-content: initial; }
.collapsed:hover .brand-text { display: grid; }
.collapsed:hover .module header { display: block; }
.collapsed:hover .label { display: initial; }
.collapsed:hover .nav-item small { display: initial; }
.collapsed:hover :deep(.admin-status-bar span) { display: initial; }
.collapsed:hover .nav-item { justify-content: flex-start; padding-inline: 7px 9px; }
@media (max-width: 980px) {
  /* 窄屏自动图标轨，悬停浮出展开 */
  .admin-sidebar { width: 64px; left: 8px; top: 8px; bottom: 8px; }
  .admin-sidebar:hover { width: 212px; border-radius: 18px;
    background: linear-gradient(180deg, rgb(42 52 57 / 55%), rgb(22 28 31 / 62%));
    -webkit-backdrop-filter: blur(20px) saturate(1.5); backdrop-filter: blur(20px) saturate(1.5);
    box-shadow: var(--glass-highlight), 0 28px 64px rgb(0 0 0 / 60%); }
  .admin-sidebar:not(:hover) .brand { display: flex; padding-inline: 0; justify-content: center; }
  .admin-sidebar:not(:hover) .brand-text, .admin-sidebar:not(:hover) .module header,
  .admin-sidebar:not(:hover) .label, .admin-sidebar:not(:hover) .nav-item small,
  .admin-sidebar:not(:hover) :deep(.admin-status-bar span) { display: none; }
  .admin-sidebar:not(:hover) .nav-item { justify-content: center; padding-inline: 4px; }
  .admin-sidebar:not(:hover) :deep(.summary) { justify-content: center; }
}
</style>
