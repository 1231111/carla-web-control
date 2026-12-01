<template>
  <div class="lidar-viewport" data-testid="lidar-viewport">
    <div ref="lidarEl" class="viewport" />
    <div class="lidar-bar">
      <span
        >Data source:
        <b>{{ sim.isCarla ? 'CARLA LiDAR' : 'DEMO LiDAR' }}</b> ({{
          sim.isCarla ? 'real point cloud' : 'simulated point cloud'
        }})</span
      >
      <AwButton size="small" aria-label="重置 LiDAR 视图" @click="onResetView()">Reset view</AwButton>
      <label class="ctl"
        >Point size
        <AwSlider
          :model-value="sim.pointSize"
          :min="1"
          :max="6"
          :step="0.5"
          aria-label="点大小"
          @change="onPointSize"
        />
      </label>
      <label class="ctl"
        >Colour
        <AwSelect
          :model-value="sim.colorMode"
          :options="colorOptions"
          size="small"
          aria-label="点云着色"
          @change="onColorMode"
        />
      </label>
      <span class="note">Drag: pan · Shift-drag: rotate · Wheel: zoom</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { AwButton, AwSelect, AwSlider } from '../../../shared/components'
import type { OptionItem } from '../../../shared/components'
import { LidarView } from './lidarView'
import type { LidarColorMode } from './lidarView'
import { useSimulationStore } from '../stores/simulation'
import { useWorkstationStore } from '../../workstation/stores/workstation'

const sim = useSimulationStore()
const ws = useWorkstationStore()
const lidarEl = ref<HTMLElement | null>(null)
let lidar: LidarView | null = null
let ro: ResizeObserver | null = null
let roTimer: ReturnType<typeof setTimeout> | null = null

const colorOptions: OptionItem[] = [
  { label: 'distance', value: 'distance' },
  { label: 'height', value: 'height' },
]

function onResetView() {
  lidar?.resetView()
}
function onPointSize(value: number) {
  sim.pointSize = value
  lidar?.setPointSize(value)
}
function onColorMode(value: string | number | null) {
  if (typeof value === 'string') {
    sim.colorMode = value as LidarColorMode
    lidar?.setColorMode(sim.colorMode)
  }
}

onMounted(() => {
  try {
    if (lidarEl.value) {
      lidar = new LidarView(lidarEl.value)
      sim.registerLidar(lidar)
      // P04：视口点选 → 工作站选择状态（与对象树双向同步，共用 selectEntity）。
      lidar.setPickHandler((id) => ws.selectEntity(id))
      if (typeof ResizeObserver !== 'undefined') {
        ro = new ResizeObserver(() => {
          if (roTimer) clearTimeout(roTimer)
          roTimer = setTimeout(() => lidar?.refreshSize(), 100)
        })
        ro.observe(lidarEl.value)
      }
    }
  } catch (e) {
    sim.setWebglError(e instanceof Error ? e.message : String(e))
  }
})

onUnmounted(() => {
  if (roTimer) clearTimeout(roTimer)
  ro?.disconnect()
  lidar?.dispose()
  sim.registerLidar(null)
})
</script>

<style scoped>
.lidar-viewport {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  background: var(--aw-color-background);
}
.viewport {
  flex: 1;
  min-height: 0;
  position: relative;
}
.viewport canvas {
  width: 100% !important;
  height: 100% !important;
  display: block;
}
.lidar-bar {
  display: flex;
  gap: 14px;
  align-items: center;
  flex-wrap: wrap;
  padding: 8px 10px;
  background: var(--aw-color-panel);
  border-top: 1px solid var(--aw-color-border);
  font-size: var(--aw-font-size-sm);
  color: var(--aw-color-text-primary);
}
.ctl {
  display: flex;
  align-items: center;
  gap: 6px;
}
.note {
  color: var(--aw-color-text-secondary);
  font-size: 11px;
}
</style>
