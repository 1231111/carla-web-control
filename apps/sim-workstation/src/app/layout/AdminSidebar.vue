<!-- src/app/layout/AdminSidebar.vue — P02 管理平台框架：侧栏。
  总规格 §8 的 8 个模块导航 + 管理首页；可折叠（宽度 220px ↔ 64px，
  折叠后只显示首字、title 属性给悬停提示）；当前路由高亮（router-link
  的 router-link-active + aria-current）。 -->
<script setup lang="ts">
import { computed } from 'vue'
import { useAppStore } from '../stores/app'
import { ADMIN_NAV_ITEMS, DASHBOARD_NAV } from './nav'

const appStore = useAppStore()
const collapsed = computed(() => appStore.sidebarCollapsed)
</script>

<template>
  <nav
    class="admin-sidebar"
    :class="{ collapsed }"
    aria-label="管理平台导航"
    data-testid="admin-sidebar"
  >
    <RouterLink
      :to="DASHBOARD_NAV.path"
      class="nav-item"
      :title="DASHBOARD_NAV.title"
      data-testid="nav-dashboard"
    >
      <span class="nav-mark" aria-hidden="true" />
      <span class="nav-label">{{ DASHBOARD_NAV.title }}</span>
    </RouterLink>
    <RouterLink
      v-for="item in ADMIN_NAV_ITEMS"
      :key="item.name"
      :to="item.path"
      class="nav-item"
      :title="item.title"
      :data-testid="`nav-${item.name}`"
    >
      <span class="nav-mark" aria-hidden="true" />
      <span class="nav-label">{{ item.title }}</span>
    </RouterLink>
    <div class="sidebar-foot">
      <span class="foot-label">管理平台框架 · P02</span>
    </div>
  </nav>
</template>

<style scoped>
.admin-sidebar {
  display: flex;
  flex-direction: column;
  width: 220px;
  flex: none;
  padding: var(--aw-space-md) 0;
  background: var(--aw-color-panel);
  border-right: 1px solid var(--aw-color-border);
  overflow-y: auto;
  overflow-x: hidden;
}
.admin-sidebar.collapsed {
  width: 64px;
}
.nav-item {
  display: flex;
  align-items: center;
  gap: var(--aw-space-md);
  height: 40px;
  padding: 0 var(--aw-space-lg);
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-md);
  text-decoration: none;
  white-space: nowrap;
  border-left: 3px solid transparent;
}
.nav-item:hover {
  background: var(--aw-color-panel-secondary);
  color: var(--aw-color-text-primary);
}
.nav-item.router-link-active {
  background: var(--aw-color-panel-secondary);
  color: var(--aw-color-text-primary);
  border-left-color: var(--aw-color-primary);
}
.nav-mark {
  width: 8px;
  height: 8px;
  flex: none;
  border-radius: 50%;
  background: var(--aw-color-border);
}
.router-link-active .nav-mark {
  background: var(--aw-color-primary);
}
.nav-label {
  overflow: hidden;
  text-overflow: ellipsis;
}
.collapsed .nav-label,
.collapsed .foot-label {
  display: none;
}
.collapsed .nav-item {
  justify-content: center;
  padding: 0;
}
.sidebar-foot {
  margin-top: auto;
  padding: var(--aw-space-md) var(--aw-space-lg) 0;
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
  white-space: nowrap;
}
</style>
