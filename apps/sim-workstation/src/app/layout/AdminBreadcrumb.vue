<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { buildBreadcrumbs } from './breadcrumb'
import { activeEntry, PRIMARY_NAV, sectionDestination } from './nav'
const route = useRoute()
const items = computed(() => {
  const crumbs = buildBreadcrumbs(route.matched)
  const parent = PRIMARY_NAV.find(entry => entry.name === activeEntry(route.meta.module ?? ''))
  if (parent && parent.path !== '/' && parent.title !== route.meta.title) {
    return [crumbs[0], { title: parent.title, path: sectionDestination(parent.name, route.query.projectId, route.query.runId) }, ...crumbs.slice(1)]
  }
  return crumbs
})
</script>
<template>
  <nav aria-label="面包屑" data-testid="admin-breadcrumb">
    <template v-for="(item, index) in items" :key="item.title">
      <RouterLink v-if="index < items.length - 1" :to="item.path">{{ item.title }}</RouterLink>
      <span v-else aria-current="page">{{ item.title }}</span>
    </template>
  </nav>
</template>
<style scoped>
nav { display: flex; align-items: center; gap: 10px; white-space: nowrap; font-size: 13px; }
a { color: var(--bench-muted); }
a::after { content: '/'; padding-left: 10px; color: #636b66; }
a:hover { color: var(--aw-color-primary); }
span { font-size: 16px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; }
@media (max-width: 900px) { a { display: none; } }
</style>
