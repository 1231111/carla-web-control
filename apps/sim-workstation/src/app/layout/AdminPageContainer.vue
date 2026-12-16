<script setup lang="ts">
import { computed, inject } from 'vue'
import { RouterLink, routeLocationKey } from 'vue-router'
import { sectionDestination, PLATFORM_MODULES, getNavItem } from './nav'
defineProps<{ title: string; subtitle?: string }>()
const route = inject(routeLocationKey, null)
const siblings = computed(() => {
  const module = String(route?.meta.module ?? '')
  const group = PLATFORM_MODULES.find(item => item.children.includes(module))
  return (group?.children ?? []).map(name => getNavItem(name))
})
</script>
<template>
  <div class="admin-page-container" data-testid="admin-page-container">
    <div class="page-head">
      <div class="page-titles">
        <h1 class="page-title">{{ title }}</h1>
        <p v-if="subtitle" class="page-subtitle">{{ subtitle }}</p>
      </div>
      <div v-if="$slots['header-actions']" class="page-actions"><slot name="header-actions" /></div>
    </div>
    <nav v-if="siblings.length > 1" aria-label="相关页面">
      <RouterLink v-for="link in siblings" :key="link.name"
        :to="sectionDestination(link.name, route?.query.projectId, route?.query.runId)">{{ link.title }}</RouterLink>
      <RouterLink v-if="route?.meta.module === 'reports'" to="/scenario-editor?panel=replay">回放分析</RouterLink>
    </nav>
    <div class="page-content"><slot /></div>
  </div>
</template>
<style scoped>
.admin-page-container { flex: 1; min-height: 0; min-width: 0; padding: 12px 16px 26px; overflow: auto;
  background: transparent; color: var(--aw-color-text-primary); }
.page-head, .page-actions, nav { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.page-head { margin-bottom: 10px; }
.page-title { margin: 0; font-size: 15px; letter-spacing: .03em; }
.admin-layout .page-title { position: absolute; height: 1px; width: 1px; overflow: hidden; clip-path: inset(50%); }
.page-subtitle { color: var(--bench-muted); font-size: 11.5px; line-height: 1.6; margin: 0; }
.page-actions { margin-left: auto; }
nav { margin-bottom: 14px; gap: 4px; border-radius: 14px;
  background: var(--glass-bg); -webkit-backdrop-filter: var(--glass-blur-soft); backdrop-filter: var(--glass-blur-soft);
  box-shadow: var(--glass-highlight), 0 12px 32px rgb(0 0 0 / 34%);
  padding: 4px; width: fit-content; max-width: 100%; }
nav a { padding: 5px 12px; border-radius: 10px; font-size: 12.5px; color: var(--aw-color-text-secondary);
  white-space: nowrap; transition: background .12s, color .12s; }
nav a:hover { color: var(--aw-color-text-primary); background: #1e2426; }
nav a.router-link-active { color: #0b1710; background: var(--aw-color-primary); font-weight: 700; }
@media (max-width: 720px) { .admin-page-container { padding-inline: 10px; } nav { width: 100%; overflow-x: auto; flex-wrap: nowrap; } }
</style>
