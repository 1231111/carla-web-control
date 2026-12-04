<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { coverBox, normalizeDetection } from '../models/presentation/detection.mjs'
import { detectionSource, frameStillDrawable, hasPairedImageResult, imageWorldScope,
  LatestDetectionFrameLoader, retainedImageSource } from '../models/presentation/drivingFrames.mjs'
import { drivingMetrics, formatDrivingValue, RetainedDrivingMetrics, steeringDisplayAngle } from '../models/presentation/drivingMetrics.mjs'
import { fetchDetectionImage } from '../models/presentation/cameraMedia'
import { displayEngineText } from '../models/presentation/displayEngineText.mjs'

const props = defineProps<{ status: any | null; telemetry: any | null; connected: boolean;
  statusReceivedAtMs: number; telemetryReceivedAtMs: number; sensorFeed?: any }>()
const labels: Record<string, string> = { person: '行人', bicycle: '自行车', car: '汽车', motorcycle: '摩托车',
  bus: '公交车', truck: '货车', 'traffic light': '交通灯', 'stop sign': '停车标志' }
const viewport = ref<HTMLElement | null>(null), now = ref(performance.now())
const size = ref({ width: 0, height: 0 }), displayed = shallowRef<any>(null), mediaError = ref('')
const session = computed(() => props.sensorFeed?.session ?? props.status?.sensor_session)
const active = computed(() => props.connected && session.value?.active !== false)
const world = computed(() => session.value?.world_id ?? props.status?.world_id ?? null)
const parent = computed(() => session.value?.ego_id ?? props.status?.ego?.id ?? null)
const camera = computed(() => session.value?.camera_id ?? props.telemetry?.sensors?.camera?.sensor_id ?? props.status?.camera_geometry?.camera_id ?? null)
const detection = computed(() => props.sensorFeed && Object.prototype.hasOwnProperty.call(props.sensorFeed, 'detection')
  ? props.sensorFeed.detection : props.status?.camera_detection ?? null)
const detectionAt = ref(performance.now())
watch(detection, () => { detectionAt.value = performance.now() }, { flush: 'sync' })
const normalized = computed(() => normalizeDetection(detection.value, { connected: active.value, cameraId: camera.value,
  parentId: parent.value, now: now.value, receivedAtMs: props.sensorFeed?.detectionReceivedAtMs ?? detectionAt.value }))
const loader = new LatestDetectionFrameLoader({
  load: fetchDetectionImage,
  publish: (value: any) => { displayed.value = value; if (value) mediaError.value = '' },
  release: (value: any) => URL.revokeObjectURL(value.url),
  onError: (cause: unknown) => { mediaError.value = displayEngineText(cause instanceof Error ? cause.message : String(cause)) }
})
watch([detection, camera, parent, world, active], () => {
  loader.setScope(world.value)
  const current = normalized.value
  const source = retainedImageSource(loader.source, current, { cameraId: camera.value, parentId: parent.value,
    disabled: detection.value?.status === 'disabled' })
  loader.setSource(source)
  if (active.value && source && hasPairedImageResult(current) && current.previewAvailable && current.previewFrame === current.frame) {
    loader.submit({ result: { ...current, observedAtMs: now.value }, receivedAt: now.value })
  }
}, { immediate: true, flush: 'post' })
const available = computed(() => {
  const scope = imageWorldScope(world.value)
  return !!(displayed.value && detectionSource(displayed.value.result) === loader.source &&
    (scope === null || displayed.value.scope === null || scope === displayed.value.scope))
})
const fresh = computed(() => available.value && active.value && normalized.value.status !== 'fault' && frameStillDrawable(displayed.value, now.value))
const boxes = computed(() => fresh.value ? displayed.value.result.detections.flatMap((item: any, index: number) => {
  if (!Object.prototype.hasOwnProperty.call(labels, item.label)) return []
  const geometry = coverBox(item.bbox, displayed.value.result.width, displayed.value.result.height, size.value.width, size.value.height)
  return geometry ? [{ key: `${displayed.value.result.frame}:${index}`, label: item.label,
    text: `${labels[item.label]} ${(item.confidence * 100).toFixed(0)}%`, style: Object.fromEntries(Object.entries(geometry).map(([key, value]) => [key, `${value}px`])) }] : []
}) : [])
const retainedMetrics = new RetainedDrivingMetrics()
const metrics = shallowRef<any>({})
function updateMetrics() {
  const current = drivingMetrics(props.status, { connected: active.value, telemetry: props.telemetry, parentId: parent.value,
    now: now.value, statusReceivedAtMs: props.statusReceivedAtMs, telemetryReceivedAtMs: props.telemetryReceivedAtMs })
  metrics.value = retainedMetrics.update(current, { now: now.value, connected: active.value, worldId: world.value,
    parentId: parent.value, imuId: props.telemetry?.sensors?.imu?.sensor_id, imuGeneration: props.telemetry?.sensors?.imu?.generation })
}
watch([() => props.status, () => props.telemetry, active, parent, world], updateMetrics, { immediate: true })
const steeringAngle = computed(() => steeringDisplayAngle(metrics.value.steeringInput))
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
  <section ref="viewport" class="live-driving" data-testid="live-driving-viewport" :data-ready="available" :data-fresh="fresh"
    :data-frame="available ? displayed.result.frame : undefined" :data-camera-id="available ? displayed.result.cameraId : undefined" aria-label="真实驾驶画面">
    <img v-if="available" class="camera-image" :src="displayed.resource.url" alt="仿真相机同帧检测画面" draggable="false" />
    <div v-for="box in boxes" :key="box.key" class="detection-box" :style="box.style" :data-label="box.label"><span>{{ box.text }}</span></div>
    <div v-if="!available" class="camera-empty" role="status"><span class="camera-symbol">▣</span><strong>{{ active ? '等待相机图像' : '等待仿真引擎连接' }}</strong><span>{{ active ? '当前会话尚无可验证的同帧检测图像' : '连接后显示真实相机画面与目标检测' }}</span><small v-if="mediaError">{{ mediaError }}</small></div>
    <div class="driving-hud" aria-label="车辆驾驶指标" :title="metrics.displayStatus || '当前自车真实测量'">
      <dl class="driving-metrics">
        <div data-driving-metric="speed"><dt>速度</dt><dd>{{ formatDrivingValue(metrics.speedKmh) }}<small>km/h</small></dd></div>
        <div data-driving-metric="acceleration" title="IMU 原始 x 分量，车辆纵向加速度"><dt>加速度</dt><dd>{{ formatDrivingValue(metrics.longitudinalAccelerationMps2, 2) }}<small>m/s²</small></dd></div>
        <div data-driving-metric="heading" title="自车实际 rotation.yaw，车身航向角"><dt>车角度</dt><dd>{{ formatDrivingValue(metrics.yawDegrees) }}<small>°</small></dd></div>
      </dl>
      <figure class="steering-instrument" :data-steering-source="metrics.steeringInput == null ? 'unavailable' : 'carla_vehicle_control'"
        title="自车 VehicleControl.steer 真实回读；±1映射为示意±135°，非方向盘机械角测量；正值顺时针右转。">
        <svg class="steering-gauge" viewBox="0 0 160 160" role="img" aria-label="三辐方向盘转向示意">
          <defs>
            <linearGradient id="live-steering-leather" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#42474c"/><stop offset=".24" stop-color="#15191e"/><stop offset=".65" stop-color="#090c11"/><stop offset="1" stop-color="#34393f"/></linearGradient>
            <linearGradient id="live-steering-metal" x1="0" y1="0" x2=".85" y2="1"><stop offset="0" stop-color="#e2e7e9"/><stop offset=".32" stop-color="#939da4"/><stop offset=".52" stop-color="#49535d"/><stop offset=".8" stop-color="#c6cdd0"/><stop offset="1" stop-color="#69747e"/></linearGradient>
            <radialGradient id="live-steering-hub" cx=".4" cy=".25" r=".8"><stop offset="0" stop-color="#3b4149"/><stop offset="1" stop-color="#10151b"/></radialGradient>
          </defs>
          <ellipse cx="80" cy="83" rx="74" ry="73" fill="#05090e" fill-opacity=".35"/>
          <g class="steering-rotation" :style="{ transform: `rotate(${steeringAngle}deg)` }" :data-steering-angle="steeringAngle" :data-steering-input="metrics.steeringInput ?? ''">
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
        </svg><figcaption><strong>方向盘示意</strong><span>{{ steeringLabel }}</span></figcaption>
      </figure>
    </div>
    <span v-if="available && !fresh" class="retained-image" role="status">{{ active ? '画面暂未更新 · 保留末次真实图像' : '连接中断 · 保留末次真实图像' }}</span>
  </section>
</template>

<style scoped>
.live-driving { position: relative; overflow: hidden; background: #070d17; color: #f8fafc; isolation: isolate; }
.camera-image { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; user-select: none; }
.camera-empty { height: 100%; display: flex; flex-direction: column; justify-content: center; align-items: center; gap: 10px; color: #94a3b8; font-size: 12px; text-align: center; padding: 20px; box-sizing: border-box; }
.camera-empty strong { color: #dce5ef; font-size: 15px; font-weight: 500; }.camera-empty small { color: #94a3b8; max-width: 80%; }.camera-symbol { font-size: 40px; color: #334155; }
.detection-box { position: absolute; border: 1px solid #59e5bf; box-sizing: border-box; pointer-events: none; }.detection-box span { position: absolute; left: -1px; bottom: 100%; white-space: nowrap; font-size: 10px; line-height: 19px; padding: 0 5px; background: #071f1dd9; color: #92ffdc; }
.driving-hud { position: absolute; left: 14px; top: 14px; pointer-events: none; width: 250px; }.driving-metrics { display: flex; margin: 0; padding: 8px 11px; gap: 13px; background: #09132170; border: 1px solid #98b6ca22; border-radius: 4px; }.driving-metrics > div { flex: 1; }.driving-metrics dt { font-size: 10px; color: #c5d1de; white-space: nowrap; }.driving-metrics dd { margin: 5px 0 0; font-size: 17px; font-weight: 500; font-variant-numeric: tabular-nums; white-space: nowrap; }.driving-metrics small { font-size: 9px; margin-left: 4px; font-weight: 400; color: #ccd6e1; }
.steering-instrument { margin: 10px 0 0; width: 108px; text-align: center; }.steering-gauge { width: 104px; height: 104px; filter: drop-shadow(0 2px 4px #0008); }.steering-rotation { transform-origin: 80px 80px; transition: transform 180ms linear; }.steering-instrument figcaption { display: flex; flex-direction: column; gap: 3px; font-size: 9px; text-shadow: 0 1px 3px #000; color: #b9c8d9; }.steering-instrument strong { font-size: 10px; font-weight: 400; color: #e4ebf3; }.retained-image { position: absolute; bottom: 12px; left: 12px; font-size: 11px; padding: 5px 8px; border-radius: 3px; background: #091321a6; color: #c3cfdf; }
@media(max-width: 1400px) { .driving-hud { width: 224px; left: 10px; top: 10px; }.driving-metrics { gap: 8px; padding: 7px 8px; }.driving-metrics dd { font-size: 15px; }.steering-instrument { width: 90px; }.steering-gauge { width: 86px; height: 86px; } }
</style>
