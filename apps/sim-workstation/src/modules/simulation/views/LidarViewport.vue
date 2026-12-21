<template>
  <div class="lidar-viewport" data-testid="lidar-viewport">
    <div class="viewport-wrap">
      <div ref="lidarEl" class="viewport" />
    </div>
    <div class="lidar-bar">
      <span>{{ sim.replayActive ? '历史轨迹回放' : '场景预览 · 暂无点云' }}</span>
      <AwButton size="small" aria-label="重置 LiDAR 视图" @click="onResetView()">重置视图</AwButton>
      <label class="ctl"
        >点大小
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
        >着色
        <AwSelect
          :model-value="sim.colorMode"
          :options="colorOptions"
          size="small"
          aria-label="点云着色"
          @change="onColorMode"
        />
      </label>
      <span class="note">拖动平移 · Shift拖动旋转 · 滚轮缩放</span>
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
  { label: '按距离', value: 'distance' },
  { label: '按高度', value: 'height' },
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
      lidar.setPointSize(sim.pointSize)
      lidar.setColorMode(sim.colorMode)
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
  sim.registerLidar(null)
  lidar?.dispose()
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
.viewport-wrap {
  flex: 1;
  min-height: 0;
  position: relative;
}
.viewport { width: 100%; height: 100%; position: relative; overflow: hidden; }
.viewport canvas {
  width: 100% !important;
  height: 100% !important;
  display: block;
  position: absolute;
  inset: 0;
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
  white-space: nowrap;
  display: flex;
  align-items: center;
  gap: 6px;
}
.note {
  color: var(--aw-color-text-secondary);
  font-size: 11px;
}
</style>
