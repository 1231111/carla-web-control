<!-- src/app/layout/AdminPageContainer.vue — P02 管理平台框架：内容区容器。
  统一内边距与标题区（标题 + 可选副标题 + header-actions 插槽）；
  内容区默认可滚动，页面内容不得超出容器。 -->
<script setup lang="ts">
defineProps<{
  /** 页面标题（一般取自路由 meta.title） */
  title: string
  /** 可选副标题 */
  subtitle?: string
}>()
</script>

<template>
  <div class="admin-page-container" data-testid="admin-page-container">
    <div class="page-head">
      <div class="page-titles">
        <h1 class="page-title">{{ title }}</h1>
        <p v-if="subtitle" class="page-subtitle">{{ subtitle }}</p>
      </div>
      <div class="page-actions">
        <slot name="header-actions" />
      </div>
    </div>
    <div class="page-content">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.admin-page-container {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  padding: var(--aw-space-lg);
  overflow-y: auto;
  background: var(--aw-color-background);
  color: var(--aw-color-text-primary);
}
.page-head {
  display: flex;
  align-items: flex-start;
  gap: var(--aw-space-lg);
  margin-bottom: var(--aw-space-lg);
  flex: none;
}
.page-titles {
  min-width: 0;
}
.page-title {
  margin: 0;
  font-size: var(--aw-font-size-xl);
  font-weight: var(--aw-font-weight-bold);
  line-height: var(--aw-line-height);
}
.page-subtitle {
  margin: var(--aw-space-xs) 0 0;
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-md);
}
.page-actions {
  margin-left: auto;
  display: flex;
  gap: var(--aw-space-sm);
  flex: none;
}
.page-content {
  min-height: 0;
}
</style>
