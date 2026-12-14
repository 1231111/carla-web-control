<script setup lang="ts">
import { useBackendStatus } from './useBackendStatus'
const { status } = useBackendStatus()
</script>
<template>
  <footer class="admin-status-bar" data-testid="admin-status-bar" :title="status.error || '管理服务 · ' + (status.checkedAt || '检查中')">
    <div class="summary" role="status">
      <i :class="status.state" />
      <span v-if="status.state === 'online'" data-testid="backend-online">管理服务在线</span>
      <span v-else-if="status.state === 'offline'" data-testid="backend-offline">后端离线 · 后端不可达</span>
      <span v-else data-testid="backend-checking">正在检查后端连接…</span>
    </div>
    <span class="timestamp">AW-HIL · {{ status.checkedAt || '测试管理平台' }}</span>
  </footer>
</template>
<style scoped>
footer { border-top: 1px solid var(--bench-line); padding: 14px 16px; font-size: 11.5px; }
.summary { display: flex; gap: 7px; align-items: center; color: var(--aw-color-text-secondary); }
i { width: 7px; height: 7px; flex: none; border-radius: 50%; background: var(--bench-muted); }
.online { background: var(--aw-color-success); }
.offline { background: var(--aw-color-danger); }
.timestamp { display: block; color: var(--bench-muted); margin-top: 5px; font: 11px var(--bench-mono); }
</style>
