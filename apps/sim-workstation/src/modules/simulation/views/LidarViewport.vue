<template>
  <div class="lidar-viewport" data-testid="lidar-viewport">
    <div class="viewport-wrap">
      <div ref="lidarEl" class="viewport" />
      <div v-if="sim.isCarla && !sim.replayActive" class="lidar-perf" data-testid="lidar-perf"
        :class="{ warning: ['stale', 'error'].includes(sim.lidarStreamState) }"
        :title="sim.lidarStreamReason || 'CPU 提交包含缓冲复制与 WebGL 命令提交，不代表 GPU 完成耗时'">
        <span>{{ streamLabel }} · {{ perf.points.toLocaleString() }} 点</span>
        <span>{{ perf.fps.toFixed(0) }} FPS · 接收 {{ perf.hz.toFixed(1) }} Hz</span>
        <span>最新到达 {{ perf.arrival || '—' }} · {{ perf.age === null ? '—' : `${perf.age.toFixed(0)} ms 前` }}</span>
        <span>CPU 提交 {{ perf.submit === null ? '—' : `${perf.submit.toFixed(2)} ms` }} · 非 GPU 完成</span>
        <span>跳过旧帧 {{ perf.coalesced }} · 替换待绘 {{ perf.replaced }} · 拒绝 {{ perf.rejected }}</span>
      </div>
    </div>
    <div class="lidar-bar">
      <span
        >Data source:
        <b>{{ sim.replayActive ? 'REPLAY' : sim.isCarla ? 'CARLA LiDAR' : 'DEMO LiDAR' }}</b> ({{
          sim.replayActive ? 'recorded state · simulated cloud' : sim.isCarla ? streamLabel : 'simulated point cloud'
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
import { computed, onMounted, onUnmounted, ref } from 'vue'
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
let perfTimer: ReturnType<typeof setInterval> | null = null
const perf = ref({ fps: 0, hz: 0, points: 0, arrival: '', age: null as number | null,
  submit: null as number | null, coalesced: 0, replaced: 0, rejected: 0 })
const streamLabel = computed(() => ({
  closed: '未连接', connecting: '连接中', open: '实时二进制点云', waiting: '等待真实回波',
  stale: '点云已过期', error: '点云连接异常',
}[sim.lidarStreamState]))

function refreshPerformance() {
  const render = lidar?.getExternalStats()
  const transport = sim.getLidarTransportStats()
  const age = transport.lastReceiveAt > 0 ? Math.max(0, performance.now() - transport.lastReceiveAt) : null
  perf.value = {
    fps: render?.fps ?? 0, hz: sim.lidarStreamState === 'open' ? transport.receivedHz : 0,
    points: render?.pointCount ?? 0,
    arrival: age === null ? '' : new Date(Date.now() - age).toLocaleTimeString('zh-CN', { hour12: false }),
    age, submit: render?.sequence !== undefined && render.sequence >= 0 ? render.cpuSubmitMs : null,
    coalesced: transport.coalesced, replaced: render?.droppedPending ?? 0, rejected: transport.rejected,
  }
}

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
      lidar.setPointSize(sim.pointSize)
      lidar.setColorMode(sim.colorMode)
      sim.registerLidar(lidar)
      perfTimer = setInterval(refreshPerformance, 250)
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
  if (perfTimer) clearInterval(perfTimer)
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
.viewport { width: 100%; height: 100%; }
.lidar-perf {
  position: absolute;
  top: 8px;
  left: 10px;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 5px 7px;
  max-width: calc(100% - 20px);
  font-size: 10px;
  line-height: 1.4;
  font-variant-numeric: tabular-nums;
  color: var(--aw-color-text-secondary);
  background: rgb(11 17 32 / 72%);
  pointer-events: none;
}
.lidar-perf.warning { color: var(--aw-color-warning); }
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
