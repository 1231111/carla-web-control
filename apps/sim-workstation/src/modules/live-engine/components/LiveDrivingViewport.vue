<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { coverBox, normalizeDetection } from '../models/presentation/detection.mjs'
import { detectionSource, frameStillDrawable, hasPairedImageResult, imageWorldScope,
  LatestDetectionFrameLoader, retainedImageSource } from '../models/presentation/drivingFrames.mjs'
import { drivingMetrics, formatDrivingValue, RetainedDrivingMetrics, steeringDisplayAngle } from '../models/presentation/drivingMetrics.mjs'
import { fetchDetectionImage } from '../models/presentation/cameraMedia'
import { useRawCameraPreview } from '../models/presentation/rawCameraPreview'
import { sensorTiming } from '../models/presentation/telemetry.mjs'
import { displayEngineText } from '../models/presentation/displayEngineText.mjs'
import type { ManualSteeringDisplay } from '../services/keyboardDriving'

const props = defineProps<{ status: any | null; telemetry: any | null; connected: boolean;
  statusReceivedAtMs: number; telemetryReceivedAtMs: number; sensorFeed?: any; manualSteering?: ManualSteeringDisplay | null; preview?: boolean }>()
const labels: Record<string, string> = { person: '行人', bicycle: '自行车', car: '汽车', motorcycle: '摩托车',
  bus: '公交车', truck: '货车', 'traffic light': '交通灯', 'stop sign': '停车标志' }
const viewport = ref<HTMLElement | null>(null), now = ref(performance.now())
const size = ref({ width: 0, height: 0 }), displayed = shallowRef<any>(null), mediaError = ref('')
const session = computed(() => props.sensorFeed?.session ?? props.status?.sensor_session)
const world = computed(() => session.value?.world_id ?? props.status?.world_id ?? null)
const cameraGeneration = computed(() => session.value?.camera_generation)
const ego = computed(() => session.value && 'ego_id' in session.value ? session.value.ego_id : props.status?.ego?.id ?? null)
const camera = computed(() => session.value && 'camera_id' in session.value ? session.value.camera_id
  : props.telemetry?.sensors?.camera?.sensor_id ?? props.status?.camera_geometry?.camera_id ?? null)
const spectator = computed(() => session.value?.camera_mode === 'spectator' && ego.value === null)
const noEgo = computed(() => props.connected && world.value != null && session.value?.ego_id === null)
const parent = computed(() => session.value && 'camera_parent_id' in session.value ? session.value.camera_parent_id : ego.value)
const vehicleActive = computed(() => props.connected && session.value?.active !== false && Number.isInteger(ego.value))
const active = computed(() => props.connected && Number.isInteger(camera.value) && Number.isInteger(parent.value)
  && (spectator.value || (vehicleActive.value && parent.value === ego.value)))
const rawQuery = computed(() => {
  const generation = cameraGeneration.value
  if (!imageWorldScope(world.value) || !Number.isInteger(camera.value) || !Number.isInteger(parent.value)
    || !Number.isInteger(generation) || !['spectator', 'ego'].includes(session.value?.camera_mode)) return null
  return new URLSearchParams({ world_id: String(world.value), camera_id: String(camera.value),
    parent_id: String(parent.value), generation: String(generation) }).toString()
})
type CameraMode = 'detection' | 'live'
const modeKey = 'aw-hil.driving-camera-mode'
function readCameraMode(): CameraMode {
  try { return localStorage.getItem(modeKey) === 'live' ? 'live' : 'detection' } catch { return 'detection' }
}
const mode = ref<CameraMode>(readCameraMode())
function selectMode(next: CameraMode) {
  mode.value = next
  try { localStorage.setItem(modeKey, next) } catch { /* The choice still applies in this tab. */ }
}
const liveMode = computed(() => mode.value === 'live' && !!rawQuery.value)
const rawTiming = computed(() => sensorTiming('camera', props.telemetry?.sensors?.camera?.config))
const detection = computed(() => props.sensorFeed && Object.prototype.hasOwnProperty.call(props.sensorFeed, 'detection')
  ? props.sensorFeed.detection : props.status?.camera_detection ?? null)
const detectionAt = ref(performance.now())
watch(detection, () => { detectionAt.value = performance.now() }, { flush: 'sync' })
const normalized = computed(() => normalizeDetection(detection.value, { connected: active.value, cameraId: camera.value,
  parentId: parent.value, now: now.value, receivedAtMs: props.sensorFeed?.detectionReceivedAtMs ?? detectionAt.value }))
const pairBusy = ref(false)
const loader = new LatestDetectionFrameLoader({
  load: fetchDetectionImage,
  onBusy: (busy: boolean) => { pairBusy.value = busy },
  publish: (value: any) => { displayed.value = value; if (value) mediaError.value = '' },
  release: (value: any) => URL.revokeObjectURL(value.url),
  onError: (cause: unknown) => { mediaError.value = displayEngineText(cause instanceof Error ? cause.message : String(cause)) }
})
watch([detection, camera, parent, world, cameraGeneration, active, noEgo, liveMode], () => {
  loader.setScope(world.value)
  const current = normalized.value
  const expected = cameraGeneration.value
  const validResult = Number.isInteger(expected) && current.generation !== expected ? null : current
  const sameRegistration = !Number.isInteger(expected) || loader.source === [camera.value, parent.value, expected].join(':')
  const source = retainedImageSource(sameRegistration ? loader.source : null, validResult, { cameraId: camera.value, parentId: parent.value,
    disabled: detection.value?.status === 'disabled' || (props.connected && !active.value) })
  loader.setSource(source)
  if (liveMode.value || !active.value) {
    if (loader.inFlight) loader.pause()
  } else if (source && validResult && hasPairedImageResult(current) && current.previewAvailable && current.previewFrame === current.frame) {
    loader.submit({ result: { ...current, worldId: imageWorldScope(world.value), observedAtMs: now.value }, receivedAt: now.value })
  }
}, { immediate: true, flush: 'post' })
const available = computed(() => {
  const scope = imageWorldScope(world.value)
  return !!(displayed.value && detectionSource(displayed.value.result) === loader.source &&
    (scope === null || displayed.value.scope === null || scope === displayed.value.scope))
})
const fresh = computed(() => available.value && active.value && normalized.value.status !== 'fault' && frameStillDrawable(displayed.value, now.value))
const needRaw = computed(() => active.value && !pairBusy.value && (liveMode.value || !fresh.value))
const { image: rawImage, error: rawError } = useRawCameraPreview(rawQuery, needRaw, computed(() => rawTiming.value.periodMs))
const showRaw = computed(() => !!rawImage.value && (liveMode.value || !available.value || (!fresh.value && rawImage.value.frame > displayed.value.result.frame)))
const rawFresh = computed(() => !!rawImage.value && active.value && now.value - rawImage.value.receivedAt < rawTiming.value.staleAfterMs)
const emptyTitle = computed(() => !props.connected ? '等待仿真引擎连接' : spectator.value ? '等待旁观相机画面'
  : noEgo.value ? '当前地图尚无自车' : '等待驾驶相机画面')
const emptyDetail = computed(() => !props.connected ? '连接后显示真实相机画面与目标检测' : noEgo.value
  ? '在「车辆运行控制」中创建自车，即可查看驾驶视角和车载点云。'
  : active.value ? '正在等待当前相机的首帧图像' : '正在等待当前自车的相机就绪')
const boxes = computed(() => !liveMode.value && !showRaw.value && fresh.value ? displayed.value.result.detections.flatMap((item: any, index: number) => {
  if (!Object.prototype.hasOwnProperty.call(labels, item.label)) return []
  const geometry = coverBox(item.bbox, displayed.value.result.width, displayed.value.result.height, size.value.width, size.value.height)
  return geometry ? [{ key: `${displayed.value.result.frame}:${index}`, label: item.label,
    text: `${labels[item.label]} ${(item.confidence * 100).toFixed(0)}%`, style: Object.fromEntries(Object.entries(geometry).map(([key, value]) => [key, `${value}px`])) }] : []
}) : [])
const retainedMetrics = new RetainedDrivingMetrics()
const metrics = shallowRef<any>({})
function updateMetrics() {
  const source = { now: now.value, connected: vehicleActive.value, worldId: world.value, parentId: ego.value }
  const current = drivingMetrics(props.status, { ...source, statusReceivedAtMs: props.statusReceivedAtMs })
  metrics.value = retainedMetrics.update(current, source)
}
watch([() => props.status, vehicleActive, ego, world], updateMetrics, { immediate: true })
const pedals = computed(() => [
  { key: 'throttle', label: '油门', value: metrics.value.throttleInput, retained: metrics.value.throttleRetained },
  { key: 'brake', label: '刹车', value: metrics.value.brakeInput, retained: metrics.value.brakeRetained }
])
const retainedPedal = computed(() => {
  const held = pedals.value.filter(pedal => pedal.retained)
  return held.length === 2 ? '踏板' : held[0]?.label
})
const steeringAngle = computed(() => props.manualSteering?.angle ?? steeringDisplayAngle(metrics.value.steeringInput))
const steeringSource = computed(() => props.manualSteering?.input ?? (metrics.value.steeringInput == null ? 'unavailable' : 'carla_vehicle_control'))
const steeringTitle = computed(() => steeringSource.value === 'wheel' ? '角度由实体方向盘轴和标定行程换算，正值为右转。'
  : steeringSource.value === 'keyboard' ? '键盘转向输入的示意角度，正值为右转。'
  : '自车 VehicleControl.steer 回读。±1 映射为示意 ±135°。')
const manualAngle = computed(() => `${steeringAngle.value > 0 ? '+' : ''}${formatDrivingValue(steeringAngle.value, steeringSource.value === 'keyboard' ? 0 : 1)}°`)
const steeringLabel = computed(() => metrics.value.steeringInput == null ? '等待真实转向控制' : metrics.value.steeringRetained ? '保留末次转向控制' : '真实转向控制')
let interval: ReturnType<typeof setInterval> | undefined, observer: ResizeObserver | undefined
onMounted(() => {
  const measure = () => { size.value = { width: viewport.value?.clientWidth ?? 0, height: viewport.value?.clientHeight ?? 0 } }
  measure(); observer = new ResizeObserver(measure); if (viewport.value) observer.observe(viewport.value)
  interval = setInterval(() => { now.value = performance.now(); updateMetrics(); loader.expire() }, 100)
})
onBeforeUnmount(() => { clearInterval(interval); observer?.disconnect(); loader.stop() })
</script>

<template>
  <section ref="viewport" class="live-driving" data-testid="live-driving-viewport" :data-ready="available || showRaw" :data-fresh="showRaw ? rawFresh : fresh"
    :data-frame="showRaw ? rawImage?.frame : available ? displayed.result.frame : undefined" :data-camera-id="showRaw ? camera : available ? displayed.result.cameraId : undefined" aria-label="真实驾驶画面">
    <img v-if="showRaw && rawImage" class="camera-image" :src="rawImage.url" alt="仿真相机原始画面" draggable="false" />
    <img v-else-if="available" class="camera-image" :src="displayed.resource.url" alt="仿真相机同帧检测画面" draggable="false" />
    <div v-for="box in boxes" :key="box.key" class="detection-box" :style="box.style" :data-label="box.label"><span>{{ box.text }}</span></div>
    <div v-if="!available && !showRaw" class="camera-empty" role="status"><span class="camera-symbol">▣</span><strong>{{ emptyTitle }}</strong><span>{{ emptyDetail }}</span><small v-if="rawError || mediaError">{{ rawError || mediaError }}</small></div>
    <span v-if="spectator && (available || showRaw)" class="spectator-label">旁观相机</span>
    <div v-if="rawQuery" class="camera-modes" role="group" aria-label="驾驶画面模式">
      <button type="button" :aria-pressed="liveMode" @click="selectMode('live')">实时画面</button>
      <button type="button" :aria-pressed="!liveMode" @click="selectMode('detection')">同帧检测</button>
    </div>
    <div v-if="$slots.takeover" class="driver-takeover-slot"><slot name="takeover" /></div>
    <div v-if="!preview && !noEgo && !spectator" class="driving-hud" aria-label="车辆驾驶指标" :title="metrics.displayStatus || '当前自车真实测量'">
      <div class="driving-readouts">
        <dl class="driving-metrics">
          <div data-driving-metric="speed"><dt>速度</dt><dd>{{ formatDrivingValue(metrics.speedKmh) }}<small>km/h</small></dd></div>
          <div data-driving-metric="acceleration" title="同帧 CARLA 车身运动加速度在车头方向上的分量"><dt>加速度</dt><dd>{{ formatDrivingValue(metrics.longitudinalAccelerationMps2, 2) }}<small>m/s²</small></dd></div>
          <div data-driving-metric="heading" title="自车实际 rotation.yaw，车身航向角"><dt>车角度</dt><dd>{{ formatDrivingValue(metrics.yawDegrees) }}<small>°</small></dd></div>
        </dl>
        <dl class="pedal-metrics" aria-label="自车踏板回读">
          <div v-for="pedal in pedals" :key="pedal.key" :data-driving-metric="pedal.key" :class="{ retained: pedal.retained }">
            <dt>{{ pedal.label }}</dt>
            <dd>
              <span class="pedal-track">
                <span v-if="pedal.value != null" class="pedal-fill" role="meter"
                  :aria-label="pedal.label + (pedal.retained ? '末次回读' : '回读')"
                  aria-valuemin="0" aria-valuemax="100" :aria-valuenow="Math.round(pedal.value * 100)"
                  :style="{ width: pedal.value * 100 + '%' }" />
              </span>
              <span class="pedal-value">{{ pedal.value == null ? '--' : Math.round(pedal.value * 100) + '%' }}</span>
            </dd>
          </div>
        </dl>
        <span v-if="retainedPedal" class="pedal-status" role="status">{{ retainedPedal }}{{ connected ? '延迟' : '离线' }} · 保留末次值</span>
      </div>
      <figure class="steering-instrument" :data-steering-source="steeringSource === 'wheel' ? 'calibrated_gamepad' : steeringSource"
        :title="steeringTitle">
        <svg class="steering-gauge" viewBox="0 0 160 160" role="img" aria-label="三辐方向盘转向示意">
          <defs>
            <linearGradient id="live-steering-leather" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#42474c"/><stop offset=".24" stop-color="#15191e"/><stop offset=".65" stop-color="#090c11"/><stop offset="1" stop-color="#34393f"/></linearGradient>
            <linearGradient id="live-steering-metal" x1="0" y1="0" x2=".85" y2="1"><stop offset="0" stop-color="#e2e7e9"/><stop offset=".32" stop-color="#939da4"/><stop offset=".52" stop-color="#49535d"/><stop offset=".8" stop-color="#c6cdd0"/><stop offset="1" stop-color="#69747e"/></linearGradient>
            <radialGradient id="live-steering-hub" cx=".4" cy=".25" r=".8"><stop offset="0" stop-color="#3b4149"/><stop offset="1" stop-color="#10151b"/></radialGradient>
          </defs>
          <ellipse cx="80" cy="83" rx="74" ry="73" fill="#05090e" fill-opacity=".35"/>
          <g class="steering-rotation" :class="{ 'hardware-wheel': steeringSource === 'wheel' }" :style="{ transform: `rotate(${steeringAngle}deg)` }" :data-steering-angle="steeringAngle" :data-steering-input="metrics.steeringInput ?? ''">
            <circle cx="80" cy="80" r="60" fill="none" stroke="#070a0e" stroke-width="24"/>
            <circle cx="80" cy="80" r="60" fill="none" stroke="url(#live-steering-leather)" stroke-width="20"/>
            <circle cx="80" cy="80" r="69" fill="none" stroke="#6e747c" stroke-opacity=".36" stroke-width="1"/>
            <circle cx="80" cy="80" r="51.5" fill="none" stroke="#80858a" stroke-opacity=".45" stroke-width=".8" stroke-dasharray="1.2 3.8"/>
            <path d="M22 62 L62 70 L66 89 L21 82 Z M138 62 L98 70 L94 89 L139 82 Z M65 98 L95 98 L91 140 L69 140 Z" fill="url(#live-steering-metal)" stroke="#10151c" stroke-width="2" stroke-linejoin="round"/>
            <path d="M28 67 L58 73 L59 80 L28 76 Z M132 67 L102 73 L101 80 L132 76 Z" fill="#151c24" stroke="#424d58" stroke-width=".6"/>
            <path d="M73 107 L87 107 L85 132 L75 132 Z" fill="#17212a" stroke="#404b56" stroke-width=".8"/>
            <rect x="35" y="71" width="12" height="2" rx="1" fill="#7c8791"/><circle cx="117" cy="73" r="2.1" fill="#7c8791"/>
            <path d="M56 61 Q80 50 104 61 L105 88 Q100 105 80 109 Q60 105 55 88 Z" fill="url(#live-steering-hub)" stroke="#454d57" stroke-width="1.2"/>
            <path d="M63 65 Q80 59 97 65" fill="none" stroke="#7a828a" stroke-opacity=".3"/>
            <circle cx="80" cy="79" r="9" fill="#18232e" stroke="#727e88"/>
            <path d="M75 83 L80 74 L85 83 M77 80 L83 80" fill="none" stroke="#c2cbd2" stroke-width="1.4" stroke-linecap="round"/>
            <text x="80" y="98" text-anchor="middle" fill="#757f89" font-size="4.5" letter-spacing="1">AIRBAG</text>
            <path d="M76 10 L84 10 L83 22 L77 22 Z" fill="#69c5e8" fill-opacity=".8"/>
          </g>
        </svg><figcaption><strong>{{ steeringSource === 'wheel' ? '实体方向盘' : steeringSource === 'keyboard' ? '键盘转向示意' : '方向盘示意' }}</strong><span>{{ manualSteering ? manualAngle : steeringLabel }}</span></figcaption>
      </figure>
    </div>
    <slot v-if="preview && (available || showRaw)" name="preview" :metrics="metrics" :spectator="spectator" />
    <span v-if="showRaw ? !rawFresh : available && !fresh" class="retained-image" role="status">{{ connected ? '画面暂未更新 · 保留末次真实图像' : '连接中断 · 保留末次真实图像' }}</span>
    <span v-else-if="showRaw && !liveMode" class="retained-image" role="status">原始相机画面 · 暂无同帧检测</span>
  </section>
</template>

<style scoped>
.driver-takeover-slot { position: absolute; top: 50px; right: 10px; z-index: 2; max-width: calc(100% - 20px); max-height: calc(100% - 54px); overflow: auto; }
.steering-rotation.hardware-wheel { transition: none; }
.live-driving { position: relative; overflow: hidden; background: #070d17; color: #f8fafc; isolation: isolate; }
.camera-image { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; user-select: none; }
.camera-modes { position: absolute; top: 10px; right: 10px; display: flex; border: 1px solid #334155; border-radius: 4px; background: #0b1120dc; overflow: hidden; }
.camera-modes button { color: #b8c5d5; border: 0; background: transparent; padding: 5px 8px; font: inherit; font-size: 11px; cursor: pointer; }
.camera-modes button[aria-pressed="true"] { background: #1e4058; color: #ebf7ff; }
.camera-modes button:focus-visible { outline: 2px solid #38bdf8; outline-offset: -2px; }
.spectator-label { position: absolute; top: 14px; left: 14px; background: #091321b3; padding: 4px 8px; font-size: 12px; border-radius: 3px; }
.camera-empty { height: 100%; display: flex; flex-direction: column; justify-content: center; align-items: center; gap: 10px; color: #94a3b8; font-size: 12px; text-align: center; padding: 20px; box-sizing: border-box; }
.camera-empty strong { color: #dce5ef; font-size: 15px; font-weight: 500; }.camera-empty small { color: #94a3b8; max-width: 80%; }.camera-symbol { font-size: 40px; color: #334155; }
.detection-box { position: absolute; border: 1px solid #59e5bf; box-sizing: border-box; pointer-events: none; }.detection-box span { position: absolute; left: -1px; bottom: 100%; white-space: nowrap; font-size: 10px; line-height: 19px; padding: 0 5px; background: #071f1dd9; color: #92ffdc; }
.driving-hud { position: absolute; left: 14px; top: 14px; pointer-events: none; width: 250px; }
.driving-readouts { position: relative; padding: 8px 11px; background: #09132170; border: 1px solid #98b6ca22; border-radius: 4px; font-variant-numeric: tabular-nums; }
.driving-metrics { display: flex; margin: 0; gap: 13px; }.driving-metrics > div { flex: 1; }.driving-metrics dt { font-size: 10px; color: #c5d1de; white-space: nowrap; }.driving-metrics dd { margin: 5px 0 0; font-size: 17px; font-weight: 500; white-space: nowrap; }.driving-metrics small { font-size: 9px; margin-left: 4px; font-weight: 400; color: #ccd6e1; }
.pedal-metrics { margin: 6px 0 0; display: grid; gap: 3px; font-size: 11px; line-height: 15px; text-shadow: 0 1px 2px #000; }
.pedal-metrics > div, .pedal-metrics dd { display: flex; align-items: center; gap: 8px; }
.pedal-metrics .retained, .pedal-status { color: #fde68a; }
.pedal-status { position: absolute; top: calc(100% + 5px); right: 0; padding: 3px 6px; font-size: 11px; background: #091321cf; border-radius: 3px; }
.pedal-metrics dd { flex: 1; margin: 0; }
.pedal-track { flex: 1; height: 6px; overflow: hidden; border-radius: 3px; background: #0b112099; box-shadow: inset 0 0 0 1px #cbd5e14d; }
.pedal-fill { display: block; height: 100%; background: #22c55e; }
[data-driving-metric="brake"] .pedal-fill { background: #ef4444; }
.pedal-value { width: 34px; text-align: right; }
.steering-instrument { margin: 10px 0 0; width: 108px; text-align: center; }.steering-gauge { width: 104px; height: 104px; filter: drop-shadow(0 2px 4px #0008); }.steering-rotation { transform-origin: 80px 80px; transition: transform 180ms linear; }.steering-instrument figcaption { display: flex; flex-direction: column; gap: 3px; font-size: 9px; text-shadow: 0 1px 3px #000; color: #b9c8d9; }.steering-instrument strong { font-size: 10px; font-weight: 400; color: #e4ebf3; }.retained-image { position: absolute; bottom: 12px; left: 12px; font-size: 11px; padding: 5px 8px; border-radius: 3px; background: #091321a6; color: #c3cfdf; }
@media(max-width: 1400px) { .driving-hud { width: 224px; left: 10px; top: 10px; }.driving-readouts { padding: 7px 8px; }.driving-metrics { gap: 8px; }.driving-metrics dd { font-size: 15px; }.steering-instrument { width: 90px; }.steering-gauge { width: 86px; height: 86px; } }
</style>
