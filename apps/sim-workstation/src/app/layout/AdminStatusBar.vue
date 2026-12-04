<!-- src/app/layout/AdminStatusBar.vue — P02 管理平台框架：状态区。
  显示后端连接状态（useBackendStatus，轮询现有 /api/v1/engine/status）：
  在线（绿点 + 引擎/适配器/状态）、离线（红点 + “后端不可达”，不假装在线）、
  检查中（灰点）。aria-live 供读屏播报状态变化。 -->
<script setup lang="ts">
import { computed } from 'vue'
import { onMounted, onBeforeUnmount } from 'vue'
import { useBackendStatus } from './useBackendStatus'
import { useLiveEngineStore } from '../../modules/live-engine/stores/liveEngine'
import LiveConnectionBadge from '../../modules/live-engine/components/LiveConnectionBadge.vue'

const { status } = useBackendStatus()
const live = useLiveEngineStore()
let releaseLive: (() => void) | null = null
onMounted(() => { releaseLive = live.acquire() })
onBeforeUnmount(() => releaseLive?.())

const checkedAtText = computed(() => {
  if (!status.value.checkedAt) return ''
  return new Date(status.value.checkedAt).toLocaleTimeString('zh-CN', { hour12: false })
})
</script>

<template>
  <footer class="admin-status-bar" aria-live="polite" data-testid="admin-status-bar">
    <span
      class="status-dot"
      :class="{
        online: status.state === 'online',
        offline: status.state === 'offline',
        checking: status.state === 'checking',
      }"
      aria-hidden="true"
    />
    <span v-if="status.state === 'online'" class="status-text" data-testid="backend-online">
      管理服务在线
    </span>
    <span v-else-if="status.state === 'offline'" class="status-text offline-text" data-testid="backend-offline">
      后端离线 · 后端不可达（/api/v1/engine/status）
      <span v-if="status.error" class="status-error">（{{ status.error }}）</span>
    </span>
    <span v-else class="status-text" data-testid="backend-checking">正在检查后端连接…</span>
    <LiveConnectionBadge :status="live.status" :sensor-feed="live.sensorFeed" :received-at-ms="live.statusReceivedAtMs" :channel-connected="live.wsState === 'open'" />
    <span v-if="checkedAtText" class="checked-at">服务检查 {{ checkedAtText }}</span>
    <span class="status-right">AW-HIL · 测试管理平台</span>
  </footer>
</template>

<style scoped>
.admin-status-bar {
  display: flex;
  align-items: center;
  gap: var(--aw-space-sm);
  height: 32px;
  flex: none;
  padding: 0 var(--aw-space-lg);
  background: var(--aw-color-panel);
  border-top: 1px solid var(--aw-color-border);
  color: var(--aw-color-text-secondary);
  font-size: var(--aw-font-size-sm);
}
.status-dot {
  width: 8px;
  height: 8px;
  flex: none;
  border-radius: 50%;
  background: var(--aw-color-text-secondary);
}
.status-dot.online {
  background: var(--aw-color-success);
}
.status-dot.offline {
  background: var(--aw-color-danger);
}
.status-text {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.offline-text {
  color: var(--aw-color-danger);
}
.status-error {
  color: var(--aw-color-text-secondary);
}
.checked-at {
  white-space: nowrap;
}
.status-right {
  margin-left: auto;
  white-space: nowrap;
}
</style>
