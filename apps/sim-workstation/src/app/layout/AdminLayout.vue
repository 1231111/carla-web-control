<!-- src/app/layout/AdminLayout.vue — P02 管理平台框架：管理布局壳。
  Header + Sidebar + Breadcrumb + 内容区（router-view）+ 状态区；
  1920×1080 适配（纵向满高、内容区内部滚动、无整体滚动）；
  只挂管理路由，/sim-workstation 不走本布局。 -->
<script setup lang="ts">
import AdminHeader from './AdminHeader.vue'
import AdminSidebar from './AdminSidebar.vue'
import AdminBreadcrumb from './AdminBreadcrumb.vue'
import AdminStatusBar from './AdminStatusBar.vue'
</script>

<template>
  <div class="admin-layout" data-testid="admin-layout">
    <AdminHeader />
    <div class="admin-body">
      <AdminSidebar />
      <main class="admin-main">
        <AdminBreadcrumb />
        <RouterView v-slot="{ Component, route }">
          <component :is="Component" :key="route.name" />
        </RouterView>
      </main>
    </div>
    <AdminStatusBar />
  </div>
</template>

<style scoped>
.admin-layout {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: var(--aw-color-background);
  color: var(--aw-color-text-primary);
  font-family: system-ui, sans-serif;
}
.admin-body {
  display: flex;
  flex: 1;
  min-height: 0;
}
.admin-main {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-width: 0;
  min-height: 0;
}
</style>
