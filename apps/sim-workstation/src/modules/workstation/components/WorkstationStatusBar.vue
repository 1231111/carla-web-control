<template>
  <footer class="statusbar" data-testid="workstation-statusbar">
    <span>Speed {{ sim.state ? (sim.state.ego.speed * 3.6).toFixed(0) : '—' }} km/h</span>
    <span>Gear {{ sim.state?.ego.gear ?? '—' }}</span>
    <span>Sim time {{ sim.simTime.toFixed(1) }}s · Frame {{ sim.state?.frameId ?? '—' }}</span>
    <span>FPS {{ sim.fps }} (measured)</span>
    <span>Algorithm {{ sim.state?.algorithm.name ?? '—' }}: {{ sim.state?.algorithm.status ?? '—' }}</span>
    <span
      >Sensors Cam {{ sim.state?.sensors.camera ?? '—' }} / LiDAR
      {{ sim.state?.sensors.lidar ?? '—' }} / Radar {{ sim.state?.sensors.radar ?? '—' }}</span
    >
    <span>Latency {{ sim.latencyMs === null ? '—' : sim.latencyMs + ' ms' }} (WS/poll est.)</span>
    <span
      >Events {{ sim.state?.events.length ?? 0 }} · Collisions {{ sim.state?.collisions ?? 0 }} ·
      Near misses {{ sim.state?.nearMisses ?? 0 }}</span
    >
    <span v-if="sim.emergency" class="emergency-flag">MRM ACTIVE</span>
    <span class="save-state" data-testid="statusbar-save-state">
      {{ ws.dirty ? '● 未保存更改' : '已保存' }}
    </span>
  </footer>
</template>

<script setup lang="ts">
import { useSimulationStore } from '../../simulation/stores/simulation'
import { useWorkstationStore } from '../stores/workstation'

const sim = useSimulationStore()
const ws = useWorkstationStore()
</script>

<style scoped>
.statusbar {
  display: flex;
  gap: 18px;
  padding: 6px 12px;
  background: var(--aw-color-panel);
  border-top: 1px solid var(--aw-color-border);
  font-size: var(--aw-font-size-sm);
  color: var(--aw-color-text-primary);
  flex-wrap: wrap;
  flex-shrink: 0;
}
.emergency-flag {
  color: var(--aw-color-danger);
  font-weight: 800;
}
.save-state {
  margin-left: auto;
  color: var(--aw-color-text-secondary);
}
</style>
