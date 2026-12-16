<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { buildBreadcrumbs } from './breadcrumb'
import { moduleOf } from './nav'
const route = useRoute()
const items = computed(() => {
  const crumbs = buildBreadcrumbs(route.matched)
  let mod
  try { mod = moduleOf(route.meta.module ?? 'dashboard') } catch { return crumbs }
  return [{ title: `${mod.index} ${mod.title}`, path: crumbs[0]?.path ?? '/' }, ...crumbs.slice(1)]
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
nav { display: flex; align-items: center; gap: 10px; white-space: nowrap; font-size: 12.5px; min-width: 0; }
a { color: var(--bench-muted); font-family: var(--bench-mono); font-size: 11.5px; letter-spacing: .05em; }
a::after { content: '/'; padding-left: 10px; color: var(--bench-faint); }
a:hover { color: var(--aw-color-primary); }
span { font-size: 15px; font-weight: 700; letter-spacing: .03em; overflow: hidden; text-overflow: ellipsis; }
@media (max-width: 900px) { a { display: none; } }
</style>
