<!-- src/app/layout/AdminBreadcrumb.vue — P02 管理平台框架：面包屑。
  按当前路由层级自动生成（breadcrumb.ts 的 buildBreadcrumbs）；
  最后一项为当前页纯文本，其余为链接；路由元信息缺失时回落到管理首页。 -->
<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { buildBreadcrumbs } from './breadcrumb'

const route = useRoute()
const items = computed(() => buildBreadcrumbs(route.matched))
</script>

<template>
  <nav class="admin-breadcrumb" aria-label="面包屑" data-testid="admin-breadcrumb">
    <template v-for="(item, index) in items" :key="item.path + item.title">
      <span v-if="index > 0" class="separator" aria-hidden="true">/</span>
      <RouterLink
        v-if="index < items.length - 1 && !item.path.includes(':')"
        :to="item.path"
        class="crumb-link"
      >
        {{ item.title }}
      </RouterLink>
      <span v-else class="crumb-current" :aria-current="index === items.length - 1 ? 'page' : undefined">
        {{ item.title }}
      </span>
    </template>
  </nav>
</template>

<style scoped>
.admin-breadcrumb {
  display: flex;
  align-items: center;
  gap: var(--aw-space-sm);
  height: 40px;
  flex: none;
  padding: 0 var(--aw-space-lg);
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-md);
  border-bottom: 1px solid var(--aw-color-border);
}
.separator {
  color: var(--aw-color-border);
}
.crumb-link {
  color: var(--aw-color-text-secondary);
  text-decoration: none;
}
.crumb-link:hover {
  color: var(--aw-color-primary);
}
.crumb-current {
  color: var(--aw-color-text-primary);
}
</style>
