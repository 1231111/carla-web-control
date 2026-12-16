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
footer { border-top: 1px solid var(--bench-line); padding: 10px 14px; font-size: 11.5px; background: #101314; }
.summary { display: flex; gap: 8px; align-items: center; color: var(--aw-color-text-secondary); }
i { width: 7px; height: 7px; flex: none; border-radius: 50%; background: var(--bench-muted); }
.online { background: var(--aw-color-success); box-shadow: 0 0 0 3px rgb(53 208 127 / 18%); }
.offline { background: var(--aw-color-danger); animation: bench-pulse 1.6s ease-in-out infinite; }
.timestamp { display: block; color: var(--bench-faint); margin-top: 4px; font: 10.5px var(--bench-mono); letter-spacing: .04em; }
</style>
