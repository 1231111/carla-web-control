<script setup lang="ts">
import { computed } from 'vue'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import { normalizeEvents } from '../../live-engine/models/presentation/telemetry.mjs'
import LiveSensorPanel from '../../live-engine/components/LiveSensorPanel.vue'
const live = useLiveEngineStore()
const events = computed(() => normalizeEvents(live.status?.platform?.events, 12).reverse())
</script>

<template>
  <section data-testid="bench-monitor" aria-label="运行监控">
    <header><strong>运行监控</strong><span>传感器读数与网关最近事件</span>
      <RouterLink to="/sim-workstation?panel=control">车辆运行 ↗</RouterLink><RouterLink to="/resources">资源监控 ↗</RouterLink><RouterLink to="/cloud-control">云控协同 ↗</RouterLink>
      <RouterLink to="/">收起监控 ×</RouterLink>
    </header>
    <LiveSensorPanel :status="live.status" :telemetry="live.telemetry" :sensor-feed="live.sensorFeed" :connected="live.connected"
      :status-received-at-ms="live.statusReceivedAtMs" :telemetry-received-at-ms="live.telemetryReceivedAtMs" />
    <div class="events">
      <p v-if="!events.length">暂无网关事件</p>
      <p v-for="item in events" :key="item.id"><time>{{ item.time || '—' }}</time><b>{{ item.category }}</b>{{ item.message }}</p>
    </div>
  </section>
</template>
<style scoped>
section { background: #14181a; border: 1px solid var(--bench-edge); border-radius: 4px; font-size: 12px; overflow: hidden; }
header, p { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; padding: 9px 13px; }
header { border-bottom: 1px solid var(--bench-line); background: #15181a; }
header strong { letter-spacing: .08em; }
header span { margin-right: auto; color: var(--bench-muted); }
header a, b { color: var(--aw-color-primary); }
.events { max-height: 156px; overflow-y: auto; }
p { border-top: 1px solid var(--bench-line); margin: 0; color: var(--aw-color-text-secondary); overflow-wrap: anywhere; }
time { font-family: var(--bench-mono); color: var(--bench-muted); font-size: 11px; }
.live-sensor-panel { background: var(--bench-line); border-block: 1px solid var(--bench-line);
  grid-template-columns: repeat(3, minmax(0,1fr)); }
.live-sensor-panel :deep(.live-sensor-card) { background: #171c1e; }
.live-sensor-panel :deep(.sensor-body) { height: 138px; }
@media (max-width: 800px) { .live-sensor-panel { grid-template-columns: minmax(0,1fr); } }
</style>
