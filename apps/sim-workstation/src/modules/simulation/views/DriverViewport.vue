<template>
  <div class="driver-viewport" data-testid="driver-viewport">
    <div ref="driverEl" class="viewport" />
    <!-- CARLA live camera: overlays the demo 3D view while frames arrive -->
    <div v-show="sim.isCarlaRunning && sim.carlaCamOk" class="carla-cam">
      <img v-if="sim.camSrc" :src="sim.camSrc" alt="CARLA camera" @load="sim.onCamLoad" />
    </div>
    <span v-if="sim.isCarlaRunning && !sim.carlaCamOk" class="cam-note"
      >CARLA camera unavailable — showing demo 3D</span
    >
    <!-- 相机控制（悬浮条，只占视口顶部一小行，不遮挡画面主体） -->
    <div class="vp-controls">
      <label class="ctl"
        >Camera
        <AwSelect
          :model-value="sim.cameraMode"
          :options="cameraOptions"
          size="small"
          aria-label="相机视角"
          @change="onCameraMode"
        />
      </label>
      <label class="ctl check"
        ><input type="checkbox" :checked="sim.followCam" @change="onFollowToggle" /> Follow camera</label
      >
      <AwButton size="small" aria-label="截图" @click="sim.takeScreenshot()">Screenshot</AwButton>
    </div>
    <p class="vp-caption">{{ sim.driverCaption }}</p>
    <span v-if="ws.tool === 'measure'" class="measure-badge" data-testid="measure-badge">{{
      ws.measureText
    }}</span>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { AwButton, AwSelect, toast } from '../../../shared/components'
import type { OptionItem } from '../../../shared/components'
import { DriverView } from './driverView'
import type { CameraMode } from './driverView'
import { useSimulationStore } from '../stores/simulation'
import { useWorkstationStore } from '../../workstation/stores/workstation'

const sim = useSimulationStore()
const ws = useWorkstationStore()
const driverEl = ref<HTMLElement | null>(null)
let driver: DriverView | null = null
let ro: ResizeObserver | null = null
let roTimer: ReturnType<typeof setTimeout> | null = null

const cameraOptions: OptionItem[] = [
  { label: 'Follow', value: 'follow' },
  { label: 'Third Person', value: 'third' },
  { label: 'Top', value: 'top' },
  { label: 'Free (drag to orbit)', value: 'free' },
]

function onCameraMode(value: string | number | null) {
  if (typeof value === 'string') sim.setCameraMode(value as CameraMode)
}
function onFollowToggle(e: Event) {
  sim.followCam = (e.target as HTMLInputElement).checked
  sim.onFollowToggle()
}

onMounted(() => {
  // WebGL context creation can throw (no GPU / WebGL disabled). Without this
  // guard the throw aborts the rest of onMounted, boot() never runs, and the
  // page misleadingly shows "Backend disconnected" while the backend is fine.
  try {
    if (driverEl.value) {
      driver = new DriverView(driverEl.value)
      sim.registerDriver(driver)
      // P04：视口点选 → 工作站选择状态（与对象树双向同步，共用 selectEntity）。
      driver.setPickHandler((id) => ws.selectEntity(id))
      // P07：编辑工具接线——工具状态、Gizmo 拖拽提交、测量点。
      driver.setTool(ws.tool)
      driver.setGizmoDragHandler({
        onGizmoDragEnd(entityId, from, to, reason) {
          const result = ws.commitGizmoDrag(entityId, from, to, reason)
          if (!result.ok && result.reason === 'out-of-bounds') {
            toast.show({ message: '超出场景边界（±100 m），本次移动已取消', type: 'error' })
          }
        },
      })
      driver.setMeasureHandler((pt) => ws.addMeasurePoint(pt))
      watch(
        () => ws.tool,
        (t) => driver?.setTool(t),
      )
      watch(
        () => ws.measurePoints,
        (pts) => driver?.setMeasurePoints(pts),
        { deep: true },
      )
      // 面板拖动改变容器尺寸时重算渲染尺寸（原只监听 window resize）。
      // ResizeObserver 回调防抖 100ms，避免拖动过程中连续重建渲染尺寸。
      if (typeof ResizeObserver !== 'undefined') {
        ro = new ResizeObserver(() => {
          if (roTimer) clearTimeout(roTimer)
          roTimer = setTimeout(() => driver?.refreshSize(), 100)
        })
        ro.observe(driverEl.value)
      }
    }
  } catch (e) {
    sim.setWebglError(e instanceof Error ? e.message : String(e))
  }
})

onUnmounted(() => {
  if (roTimer) clearTimeout(roTimer)
  ro?.disconnect()
  driver?.dispose()
  sim.registerDriver(null)
})
</script>

<style scoped>
.driver-viewport {
  position: relative;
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
.carla-cam {
  position: absolute;
  inset: 0;
  z-index: 5;
  background: #000;
}
.carla-cam img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.cam-note {
  position: absolute;
  bottom: 8px;
  left: 8px;
  z-index: 6;
  font-size: 11px;
  background: rgba(127, 29, 29, 0.85);
  color: #fff;
  padding: 3px 8px;
  border-radius: 4px;
  pointer-events: none;
}
.vp-controls {
  position: absolute;
  top: 8px;
  right: 8px;
  z-index: 6;
  display: flex;
  gap: 10px;
  align-items: center;
  background: rgba(11, 14, 19, 0.75);
  border: 1px solid var(--aw-color-border);
  border-radius: var(--aw-radius-md);
  padding: 4px 8px;
  font-size: var(--aw-font-size-sm);
  color: var(--aw-color-text-primary);
}
.ctl {
  display: flex;
  align-items: center;
  gap: 6px;
}
.ctl.check {
  cursor: pointer;
}
.vp-caption {
  position: absolute;
  bottom: 8px;
  left: 8px;
  z-index: 6;
  margin: 0;
  max-width: 70%;
  font-size: 11px;
  color: var(--aw-color-text-secondary);
  background: rgba(11, 14, 19, 0.6);
  padding: 2px 6px;
  border-radius: 4px;
  pointer-events: none;
}
.measure-badge {
  position: absolute;
  top: 8px;
  left: 8px;
  z-index: 6;
  font-size: 12px;
  font-weight: 600;
  color: #1a1005;
  background: var(--aw-color-warning);
  padding: 4px 10px;
  border-radius: 4px;
  pointer-events: none;
}
</style>
