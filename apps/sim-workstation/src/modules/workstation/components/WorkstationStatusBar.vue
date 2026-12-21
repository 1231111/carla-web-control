<template>
  <footer class="statusbar" data-testid="workstation-statusbar">
    <span>车速 {{ sim.state ? (sim.state.ego.speed * 3.6).toFixed(0) : '—' }} km/h</span>
    <span>挡位 {{ sim.state?.ego.gear ?? '—' }}</span>
    <span>仿真时间 {{ sim.simTime.toFixed(1) }}s · 帧 {{ sim.state?.frameId ?? '—' }}</span>
    <span>帧率 {{ sim.fps }}（实测）</span>
    <span>算法 {{ sim.state?.algorithm.name ?? '—' }}: {{ sim.state?.algorithm.status ?? '—' }}</span>
    <span
      >传感器 相机 {{ sim.state?.sensors.camera ?? '—' }} / LiDAR
      {{ sim.state?.sensors.lidar ?? '—' }} / Radar {{ sim.state?.sensors.radar ?? '—' }}</span
    >
    <span>时延 {{ sim.latencyMs === null ? '—' : sim.latencyMs + ' ms' }} （往返）</span>
    <span
      >事件 {{ sim.state?.events.length ?? 0 }} · 碰撞 {{ sim.state?.collisions ?? 0 }} ·
      近失 {{ sim.state?.nearMisses ?? 0 }}</span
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
