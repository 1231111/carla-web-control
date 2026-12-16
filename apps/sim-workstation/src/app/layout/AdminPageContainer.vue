<script setup lang="ts">
import { inject } from 'vue'
import { RouterLink, routeLocationKey } from 'vue-router'
defineProps<{ title: string; subtitle?: string }>()
const route = inject(routeLocationKey, null)
</script>
<template>
  <div class="admin-page-container" data-testid="admin-page-container">
    <div class="page-head">
      <div class="page-titles">
        <h1 class="page-title">{{ title }}</h1>
        <p v-if="subtitle" class="page-subtitle">{{ subtitle }}</p>
      </div>
      <!-- 左侧菜单是页面间导航的唯一入口，页内不再重复同组页签；
           回放分析是菜单里没有的子功能，保留为测评报告页的小入口。 -->
      <div v-if="$slots['header-actions'] || route?.meta.module === 'reports'" class="page-actions">
        <RouterLink v-if="route?.meta.module === 'reports'" class="replay-link"
          to="/scenario-editor?panel=replay">回放分析</RouterLink>
        <slot name="header-actions" />
      </div>
    </div>
    <div class="page-content"><slot /></div>
  </div>
</template>
<style scoped>
.admin-page-container { flex: 1; min-height: 0; min-width: 0; padding: 12px 16px 26px; overflow: auto;
  background: transparent; color: var(--aw-color-text-primary); }
.page-head, .page-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.page-head { margin-bottom: 10px; }
.page-title { margin: 0; font-size: 15px; letter-spacing: .03em; }
.admin-layout .page-title { position: absolute; height: 1px; width: 1px; overflow: hidden; clip-path: inset(50%); }
.page-subtitle { color: var(--bench-muted); font-size: 11.5px; line-height: 1.6; margin: 0; }
.page-actions { margin-left: auto; }
.replay-link { font-size: 12.5px; color: var(--aw-color-text-secondary); white-space: nowrap; }
.replay-link:hover { color: var(--aw-color-text-primary); }
@media (max-width: 720px) { .admin-page-container { padding-inline: 10px; } }
</style>
