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
  background:
    radial-gradient(900px 520px at 18% -8%, rgb(53 208 127 / 22%), transparent 62%),
    radial-gradient(820px 560px at 88% 4%, rgb(83 199 192 / 17%), transparent 60%),
    radial-gradient(760px 620px at 62% 108%, rgb(53 208 127 / 13%), transparent 64%),
    repeating-linear-gradient(0deg, rgb(255 255 255 / 1.6%) 0 1px, transparent 1px 56px),
    repeating-linear-gradient(90deg, rgb(255 255 255 / 1.6%) 0 1px, transparent 1px 56px),
    linear-gradient(160deg, #0d1113, #090b0c 58%, #0b0f10);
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
