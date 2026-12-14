<script setup lang="ts">
import AdminHeader from './AdminHeader.vue'
import AdminSidebar from './AdminSidebar.vue'
import './admin-theme.css'
</script>

<template>
  <div class="admin-layout" data-testid="admin-layout">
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
  height: 100%;
  display: flex;
  color: var(--aw-color-text-primary);
  background: var(--aw-color-background);
  font: 13.5px/1.55 "Noto Sans SC", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
}
.admin-main { display: flex; flex-direction: column; flex: 1; min-width: 0; min-height: 0; }
</style>
