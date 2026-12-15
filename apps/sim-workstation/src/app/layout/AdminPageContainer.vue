<script setup lang="ts">
import { computed, inject } from 'vue'
import { RouterLink, routeLocationKey } from 'vue-router'
import { sectionDestination, sectionLinks } from './nav'
defineProps<{ title: string; subtitle?: string }>()
const route = inject(routeLocationKey, null)
const siblings = computed(() => sectionLinks(route?.meta.module ?? ''))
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
.admin-page-container { flex: 1; min-height: 0; min-width: 0; padding: 16px 18px 30px; overflow: auto; background: var(--aw-color-background); color: var(--aw-color-text-primary); }
.page-head, .page-actions, nav { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.page-head { margin-bottom: 14px; }
.page-title { margin: 0; font-size: 16px; }
.admin-layout .page-title { position: absolute; height: 1px; width: 1px; overflow: hidden; clip-path: inset(50%); }
.page-subtitle { color: var(--aw-color-text-secondary); font-size: 12px; line-height: 1.6; margin: 0; }
.page-actions { margin-left: auto; }
nav { margin-bottom: 16px; gap: 5px; }
nav a { padding: 6px 13px; border-radius: 6px; font-size: 13px; color: var(--aw-color-text-secondary); background: var(--aw-color-panel); border: 1px solid var(--bench-line); }
nav a:hover { color: var(--aw-color-text-primary); }
nav a.router-link-active { color: #c9f2da; border-color: #347a53; background: #1c3127; }
@media (max-width: 720px) { .admin-page-container { padding-inline: 10px; } }
</style>
