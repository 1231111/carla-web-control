<!-- src/app/views/NotFoundView.vue — P02：404 页（独立路由，不挂管理布局）。
  用 P01 的 AwError 组件；提供返回管理首页的入口。 -->
<script setup lang="ts">
import { useRouter } from 'vue-router'
import { AwButton, AwError } from '../../shared/components'

const router = useRouter()

function goHome(): void {
  void router.push('/')
}
</script>

<template>
  <div class="not-found" data-testid="not-found-view">
    <AwError title="页面不存在" message="访问的地址不存在或已被移动（404）。" :show-retry="false" />
    <AwButton variant="primary" data-testid="not-found-home" @click="goHome">返回管理首页</AwButton>
  </div>
</template>

<style scoped>
.not-found {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--aw-space-lg);
  height: 100%;
  background: var(--aw-color-background);
  color: var(--aw-color-text-primary);
}
</style>
