<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { LidarScene } from '../renderer/LidarScene.js'
import { LidarFeed } from '../renderer/LidarFeed'
import type { LidarFeedStatus, LidarMeta, OverlayCounts } from '../renderer/LidarFeed'
import { displayEngineText } from '../models/presentation/displayEngineText.mjs'

const props = withDefaults(defineProps<{
  connected: boolean
  actors?: any[]
  ego?: any
  actorEgo?: any
  currentMap?: string
  worldId?: string | null
  cameraGeometry?: any
}>(), { actors: () => [], ego: null, actorEgo: null, currentMap: '', cameraGeometry: null })
const mount = ref<HTMLElement | null>(null)
let scene: LidarScene | null = null, observer: LidarFeed | null = null
const color = ref('height'), range = ref(80), size = ref(2), settingsOpen = ref(false), overlayEnabled = ref(true)
const error = ref(''), roadState = ref('loading'), roadMessage = ref('')
const meta = ref<LidarMeta>({ count: 0, frame: null, intensity: false, scans: 0 })
const feed = ref<LidarFeedStatus>({ state: 'waiting', message: '等待仿真引擎点云', received: 0 })
const overlayCounts = ref<OverlayCounts>({ surfaces: 0, crosswalks: 0, actors: 0 })
const colorLabel = computed(() => color.value === 'height' ? '高度' : color.value === 'distance' ? '距离' : '强度')
const overlayLabel = computed(() => !overlayEnabled.value ? '已关闭地图 / Actor 叠加' : `地图 / Actor 真值叠加 · 非感知结果 · ${roadState.value === 'ready'
  ? `${overlayCounts.value.surfaces} 路面 / ${overlayCounts.value.crosswalks} 斑马线 / ${overlayCounts.value.directionArrows ?? 0} 转向箭头` : roadState.value === 'error' ? '地图更新失败（保留已有地图）'
    : roadState.value === 'missing' ? roadMessage.value : roadState.value === 'offline' ? '未连接' : '地图加载中'} · ${overlayCounts.value.actors} 参与者`)

function syncContext() {
  observer?.setContext({ connected: props.connected, actors: props.actors, ego: props.ego,
    actorEgo: props.actorEgo, currentMap: props.currentMap, worldId: props.worldId, cameraGeometry: props.cameraGeometry })
}
function setColor(event: Event) { color.value = (event.target as HTMLSelectElement).value; observer?.setColor(color.value) }
function setRange(event: Event) { range.value = Number((event.target as HTMLSelectElement).value); observer?.setRange(range.value) }
function setSize(event: Event) { size.value = Number((event.target as HTMLInputElement).value); scene?.setPointSize(size.value) }
function setOverlay(event: Event) { overlayEnabled.value = (event.target as HTMLInputElement).checked; scene?.setOverlayVisible(overlayEnabled.value) }
onMounted(() => {
  try {
    scene = new LidarScene(mount.value!, message => { error.value = message })
    observer = new LidarFeed(scene, {
      meta: value => { meta.value = value }, feed: value => { feed.value = value },
      road: (state, message) => { roadState.value = state; roadMessage.value = message },
      overlay: value => { overlayCounts.value = value },
    })
    syncContext()
  } catch (cause) { error.value = `三维点云初始化失败：${cause instanceof Error ? cause.message : String(cause)}` }
})
// Actor boxes update at 10 Hz, so the Actor array reference (never a deep walk
// of every box) is what triggers a re-sync.
watch(() => [props.connected, props.actors, props.ego, props.actorEgo, props.currentMap, props.worldId, props.cameraGeometry], syncContext)
onBeforeUnmount(() => { observer?.dispose(); observer = null; scene?.dispose(); scene = null })
defineExpose({ getScene: () => scene })
</script>

<template>
  <section class="live-lidar lidar-3d" data-testid="live-lidar-viewport" :data-feed-state="feed.state" aria-label="真实激光雷达视口">
    <div ref="mount" class="lidar-scene" />
    <div class="lidar-heading"><div :title="displayEngineText(`${feed.message} · 数据帧 ${meta.frame ?? '—'}${meta.scans > 1 ? ` · ${meta.scans} 帧短时合并` : ''}`)">
      <strong>LiDAR <span>三维点云</span></strong><small>{{ meta.count.toLocaleString() }} 点 · {{ range }} m · {{ colorLabel }}着色</small>
    </div></div>
    <div v-if="error || feed.state !== 'live'" :class="meta.count ? 'lidar-notice' : 'lidar-empty'" role="status">
      <strong>{{ displayEngineText(error || feed.message) }}</strong><span v-if="!meta.count">接收真实激光雷达数据后显示三维场景</span>
    </div>
    <div class="lidar-toolbar" aria-label="点云显示设置">
      <div class="lidar-presets">
        <button type="button" @click="scene?.resetView('pointcloud')">点云视角</button>
        <button type="button" @click="scene?.resetView('top')">俯视</button>
        <button type="button" :disabled="!cameraGeometry" :title="cameraGeometry ? '使用实际相机安装位置与视场角' : '尚无当前相机标定参数'" @click="scene?.resetView('camera')">相机视角</button>
      </div>
      <button type="button" class="lidar-settings-toggle" :class="{ active: settingsOpen }" :aria-expanded="settingsOpen" aria-controls="live-lidar-render-options" @click="settingsOpen = !settingsOpen">显示设置 <span aria-hidden="true">{{ settingsOpen ? '⌄' : '⌃' }}</span></button>
    </div>
    <div v-if="settingsOpen" id="live-lidar-render-options" class="lidar-render-options" aria-label="点云高级显示设置">
      <label>着色<select aria-label="点云着色" :value="color" @change="setColor"><option value="height">高度</option><option value="distance">距离</option><option value="intensity" :disabled="!meta.intensity">回波强度{{ !meta.intensity ? '（无数据）' : '' }}</option></select></label>
      <label>范围<select aria-label="点云范围" :value="range" @change="setRange"><option :value="40">40 m</option><option :value="80">80 m</option><option :value="120">120 m</option></select></label>
      <label class="lidar-size">点大小<input aria-label="点大小" type="range" min="1" max="4" step="0.2" :value="size" @input="setSize" /></label>
      <label class="lidar-overlay-toggle"><input aria-label="地图与参与者叠加" type="checkbox" :checked="overlayEnabled" @change="setOverlay" />地图 / 参与者</label>
      <small class="lidar-settings-details">{{ meta.count.toLocaleString() }} 点 · 数据帧 {{ meta.frame ?? '—' }}{{ meta.scans > 1 ? ` · ${meta.scans} 帧短时合并` : '' }} · 自车模型示意</small>
      <small class="lidar-settings-details" :title="displayEngineText(roadMessage)">{{ displayEngineText(overlayLabel) }} · 建筑为实测点云轮廓</small>
    </div>
    <div class="lidar-caption">
      <div class="lidar-color-key"><span>{{ color === 'height' ? '低' : color === 'distance' ? '近' : '弱' }}</span><i :class="{ height: color === 'height' }" /><span>{{ color === 'height' ? '高' : color === 'distance' ? '远' : '强' }}</span></div>
      <span class="lidar-navigation-help" title="左键旋转 · 右键平移 · 滚轮缩放 · 双击复位">拖动旋转 · 滚轮缩放</span>
      <span class="lidar-model-note" title="公开三维SUV素材，仅示意自车位置和方向；不是当前车辆精确外观或扫描回波，车顶装备为示意">自车模型示意</span>
      <span class="lidar-truth-status" :title="displayEngineText(`点云为真实回波；${overlayLabel}；自车三维模型为示意。${roadMessage}`)">{{ overlayEnabled ? '真值辅助 · 非感知结果' : '仅实测点云' }}{{ roadState === 'error' && overlayEnabled ? ' · 地图更新失败' : '' }}</span>
    </div>
  </section>
</template>

<style scoped>
.live-lidar { position: relative; width: 100%; height: 100%; min-height: 320px; overflow: hidden; background: #03070b; }
.lidar-scene { position: absolute; inset: 0; }
.lidar-scene :deep(canvas) { display: block; width: 100%; height: 100%; outline: none; touch-action: none; }
.lidar-heading { position: absolute; z-index: 5; inset: 0 0 auto; display: flex; align-items: flex-start; padding: 16px 18px 26px; background: linear-gradient(#03070bc0, transparent); pointer-events: none; }
.lidar-heading strong { display: block; color: #e4f1ff; font-size: 16px; letter-spacing: .07em; }
.lidar-heading strong span { font-size: 11px; font-weight: 400; margin-left: 6px; letter-spacing: .08em; }
.lidar-heading small { display: block; margin-top: 5px; color: #9ab0c7; font-size: 10px; }
.lidar-toolbar { position: absolute; z-index: 6; left: 14px; bottom: 42px; display: flex; gap: 10px; padding: 5px; max-width: calc(100% - 28px); border: 1px solid #8ba6d026; border-radius: 5px; background: #081019b8; backdrop-filter: blur(7px); color: #9db0ca; font-size: 10px; }
.lidar-toolbar button, .lidar-render-options select { width: auto; min-height: 24px; margin: 0; padding: 4px 7px; border: 1px solid #344354; border-radius: 3px; color: #c9d9e8; background: #101d29; font-size: 10px; cursor: pointer; }
.lidar-toolbar button:hover, .lidar-toolbar button.active { background: #203a4b; border-color: #496b80; }
.lidar-toolbar button:disabled { opacity: .4; cursor: default; }
.lidar-toolbar button:focus-visible, .lidar-render-options select:focus-visible, .lidar-render-options input:focus-visible { outline: 2px solid #5eacff; outline-offset: 2px; }
.lidar-render-options { position: absolute; z-index: 6; top: 76px; right: 14px; display: flex; flex-wrap: wrap; align-items: center; gap: 12px 16px; width: 320px; box-sizing: border-box; max-width: calc(100% - 28px); padding: 12px; border: 1px solid #3c5366; border-radius: 5px; background: #081019ee; backdrop-filter: blur(9px); color: #a7bacb; font-size: 11px; }
.lidar-render-options label { display: flex; align-items: center; gap: 7px; }
.lidar-settings-details { width: 100%; color: #8196a8; font-size: 9px; line-height: 1.5; }
.lidar-settings-toggle span { margin-left: 3px; color: #86a7bc; }
.lidar-presets { display: flex; gap: 4px; }
.lidar-size input { width: 68px; padding: 0; margin: 0; accent-color: #4f9aff; }
.lidar-overlay-toggle input { width: 13px; height: 13px; padding: 0; margin: 0; accent-color: #4f9aff; }
.lidar-caption { position: absolute; z-index: 5; bottom: 13px; left: 18px; right: 18px; display: flex; flex-wrap: wrap; align-items: center; gap: 5px 15px; color: #71889b; pointer-events: auto; font-size: 9px; }
.lidar-caption .lidar-truth-status { color: #9ab6ce; }
.lidar-color-key { display: inline-flex; align-items: center; gap: 8px; }
.lidar-color-key i { display: block; width: 88px; height: 3px; background: linear-gradient(90deg,#0920ff,#007bff,#00f5ef,#33ff21,#fff007,#ff1506); border-radius: 2px; }
.lidar-color-key i.height { background: linear-gradient(90deg,#42616c 0%,#42616c 8%,#00d8ee 30%,#33ff21 58%,#fff007 80%,#ff1506 100%); }
.lidar-empty { position: absolute; z-index: 4; inset: 35% 8% auto; display: flex; flex-direction: column; align-items: center; gap: 10px; text-align: center; color: #a8bcd6; pointer-events: none; }
.lidar-empty strong { font-size: 14px; font-weight: 500; }.lidar-empty span { font-size: 11px; color: #7289a6; }
.lidar-notice { position: absolute; z-index: 5; top: 82px; left: 20px; padding: 6px 10px; border: 1px solid #81623d; border-radius: 4px; background: #302417d9; color: #f1c47d; font-size: 11px; pointer-events: none; }
@media (max-width: 1500px) { .lidar-navigation-help { display: none; } }
@media (max-width: 1100px) { .lidar-heading { padding: 12px; }.lidar-heading strong { font-size: 14px; }.lidar-toolbar { left: 8px; gap: 5px; }.lidar-render-options { right: 8px; max-width: calc(100% - 16px); } }
</style>
