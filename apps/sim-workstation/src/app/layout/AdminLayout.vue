<script setup lang="ts">
import { useAppStore } from '../stores/app'
import AdminHeader from './AdminHeader.vue'
import AdminSidebar from './AdminSidebar.vue'
import './admin-theme.css'
const app = useAppStore()
</script>

<template>
  <div class="admin-layout" :class="{ 'sidebar-collapsed': app.sidebarCollapsed }" data-testid="admin-layout">
    <AdminSidebar />
    <main class="admin-main">
      <AdminHeader />
      <RouterView v-slot="{ Component, route }">
        <component :is="Component" :key="route.name" />
      </RouterView>
    </main>
  </div>
</template>

<style scoped>
.admin-layout {
  --sidebar-w: 212px;
  position: relative;
  height: 100%;
  color: var(--aw-color-text-primary);
  background: var(--bench-canvas-bg);
  font: 13.5px/1.55 "Noto Sans SC", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
}
.admin-layout.sidebar-collapsed { --sidebar-w: 64px; }
/* 内容全宽铺满并延展到悬浮菜单下方，左侧安全内边距避免文字被菜单压住 */
.admin-main { display: flex; flex-direction: column; width: 100%; height: 100%; min-width: 0; min-height: 0;
  padding-left: calc(var(--sidebar-w) + 24px);
  transition: padding-left .24s cubic-bezier(.4,0,.2,1); }
@media (max-width: 980px) {
  .admin-layout { --sidebar-w: 64px; }
}
@media (prefers-reduced-motion: reduce) {
  .admin-main { transition: none; }
}
</style>
