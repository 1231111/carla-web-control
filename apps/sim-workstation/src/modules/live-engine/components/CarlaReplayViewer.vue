<script setup lang="ts">
import { computed, onBeforeUnmount, shallowRef, watch } from 'vue'
import { api } from '../../../api'
import { AwButton } from '../../../shared/components'
import { isCarlaRunReplay, type CarlaRunReplayPage } from '../../simulation/models/replay'
import BodyVelocityReadout from './BodyVelocityReadout.vue'
import SensorFaultEvidence from './SensorFaultEvidence.vue'
import TrafficEvidence from '../../simulation/components/TrafficEvidence.vue'
import RunTimeline from '../../simulation/components/RunTimeline.vue'

const props = defineProps<{ runId: string }>()
const emit = defineEmits<{ (event: 'close'): void }>()

const page = shallowRef<CarlaRunReplayPage | null>(null)
const request = shallowRef<AbortController | null>(null)
const error = shallowRef('')
let requestedIndex = 0
const loading = computed(() => request.value !== null)
const frame = computed(() => page.value?.frames[0]?.recordedFrame)
const observation = computed(() => page.value?.frames[0]?.algorithmStep?.observation)
const algorithm = computed(() => observation.value?.sensorAlgorithm)
const rawArchive = computed(() => {
  const archive = page.value?.recording.rawSensorArchive
  return archive?.schemaVersion === 'aw-hil.carla-raw-sensors/1' ? archive : null
})
const sensorLabels = { camera: '相机', lidar: 'LiDAR', radar: '毫米波雷达' }
const archiveLabels = { complete: '已确认完整', partial: '部分记录', failed: '归档失败' }
const algorithmLabels = { priming: '制动采集首帧', applied: '控制指令已确认', 'safe-stop': '故障制动已确认' }
const rawCoverage = computed(() => page.value?.recording.rawSensorCoverage ?? rawArchive.value?.status)
const algorithmCoverage = computed(() => page.value?.recording.sensorAlgorithmCoverage)
const collisionEvidence = computed(() => {
  const evidence = page.value?.recording.collisionEvidence
  return evidence?.schemaVersion === 'aw-hil.carla-collision-evidence/1' && evidence.coverage === 'sparse' ? evidence : null
})
const collisionEvents = computed(() => {
  const sensorId = collisionEvidence.value?.sensorId
  return sensorId === undefined ? [] : (page.value?.events ?? []).filter(event => event.type === 'collision'
    && event.source === 'carla-collision-sensor' && event.sensorId === sensorId)
})

async function load(index: number) {
  requestedIndex = index
  request.value?.abort()
  const controller = new AbortController()
  const runId = props.runId
  request.value = controller
  error.value = ''
  try {
    const result = await api.getReplay(runId, index, index, controller.signal)
    if (controller.signal.aborted || props.runId !== runId) return
    const [row] = result.frames
    if (!isCarlaRunReplay(result) || result.runId !== runId || result.fromFrame !== index
      || result.frames.length !== (result.totalFrames === 0 ? 0 : 1)
      || (row && (!('recordedFrame' in row) || !row.recordedFrame
        || row.recordedFrame.schemaVersion !== result.recording.schemaVersion
        || row.recordedFrame.frame !== row.frameId))) {
      throw new Error('回放记录格式或 Run 来源不匹配')
    }
    page.value = result
  } catch (cause) {
    if (!controller.signal.aborted && props.runId === runId) {
      error.value = cause instanceof Error ? cause.message : String(cause)
    }
  } finally {
    if (request.value === controller) request.value = null
  }
}

watch(() => props.runId, () => {
  page.value = null
  void load(0)
}, { immediate: true })
onBeforeUnmount(() => request.value?.abort())

function display(value: number | null | undefined, decimals = 3) {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(decimals) : '—'
}

function vector(x: number, y: number, z: number) {
  return [x, y, z].map(value => display(value)).join(' / ')
}
</script>

<template>
  <section class="carla-replay" data-testid="carla-replay-viewer" aria-label="CARLA 遥测回放">
    <div class="actions">
      <strong>CARLA 遥测回放</strong>
      <span class="muted">只读归档</span>
      <AwButton size="small" @click="emit('close')">关闭遥测回放</AwButton>
    </div>
    <RunTimeline :run-id="runId" mode="single-ai" />
    <p v-if="loading" role="status">正在读取归档帧…</p>
    <div v-if="error" class="error" role="alert">
      {{ error }}
      <AwButton size="small" @click="load(requestedIndex)">重试读取</AwButton>
    </div>
    <template v-if="page">
      <dl class="values">
        <dt>执行 Run ID</dt><dd>{{ page.runId }}</dd>
        <dt>场景 / 算法版本</dt><dd>{{ page.recording.scenarioVersionId ?? '—' }} / {{ page.recording.algorithmVersionId ?? '—' }}</dd>
        <dt>帧证据</dt><dd>{{ page.recording.observedFrames }} / {{ page.recording.expectedFrames }} 帧，缺自车状态 {{ page.recording.missingEgoFrames }} 帧</dd>
        <template v-if="algorithmCoverage">
          <dt>外部算法证据</dt>
          <dd>首帧采集 {{ algorithmCoverage.primingFrames }} · 控制确认 {{ algorithmCoverage.appliedFrames }} ·
            故障制动 {{ algorithmCoverage.safeStopFrames }} · 缺证 {{ algorithmCoverage.missingFrames }}</dd>
        </template>
      </dl>
      <TrafficEvidence :coverage="page.recording.trafficCoverage" :preparation="page.recording.trafficPreparation"
        :cleanup="page.recording.trafficCleanup" :plan-hash="page.recording.trafficPlanHash"
        :measurement="page.frames[0]?.trafficFrame" :clock-frame="frame?.frame" :pending="loading || !!error" stopped />
      <SensorFaultEvidence :coverage="page.recording.sensorFaultCoverage" :receipt="algorithm?.fault"
        :input-frame="observation?.frame" stopped />
      <div v-if="rawArchive" data-testid="carla-raw-sensor-summary">
        <p class="muted">原始传感器归档 · {{ rawCoverage ? archiveLabels[rawCoverage] : '待核查' }}</p>
        <ul>
          <li v-for="sensor in rawArchive.sensors" :key="sensor.kind">
            {{ sensorLabels[sensor.kind] }} · {{ sensor.sampleCount }} 个样本 ·
            {{ sensor.missingCount === null ? '采样完整性未核实' : (sensor.missingCount + ' 帧缺失') }} ·
            {{ sensor.droppedCount }} 个样本丢弃
          </li>
        </ul>
      </div>
      <p v-else-if="!page.recording.rawSensors" class="muted">未归档相机、LiDAR 等原始传感器数据。</p>
      <p v-if="page.recording.rawSensorArchiveError" class="muted">原始传感器归档异常，详情见运行日志。</p>
      <section v-if="collisionEvidence" data-testid="carla-collision-evidence" aria-label="CARLA 碰撞证据">
        <p class="muted">碰撞传感器 {{ collisionEvidence.sensorId }} · 已确认 {{ collisionEvidence.sampleCount }} 条
          <template v-if="collisionEvidence.droppedCount"> · 丢弃 {{ collisionEvidence.droppedCount }} 条</template>
          <template v-if="collisionEvidence.unverifiedCount"> · 未核实 {{ collisionEvidence.unverifiedCount }} 条</template>
        </p>
        <p v-if="collisionEvidence.sampleCount === 0" class="muted">缺少可证实的碰撞事件，测评结论无法判定。</p>
        <ul v-if="collisionEvents.length" class="collision-events">
          <li v-for="event in collisionEvents" :key="`${event.frame}-${event.otherActorId}`">
            帧 {{ event.frame }} · {{ event.otherActorType }} #{{ event.otherActorId }}
            <template v-if="event.normalImpulse"> · 法向冲量 {{ vector(event.normalImpulse.x, event.normalImpulse.y, event.normalImpulse.z) }} N·s</template>
          </li>
        </ul>
      </section>
      <p v-else-if="page.recording.collisionEvidenceError === 'invalid_summary'" class="muted">碰撞证据校验失败。</p>
      <p v-else-if="page.recording.collisionEvidenceError === 'missing_summary'" class="muted">已挂载碰撞传感器，缺少停止时的碰撞证据。</p>
      <p v-else-if="!page.recording.collisionEvents" class="muted">未归档可验证的碰撞事件。</p>
      <p v-if="!page.recording.participants && !page.recording.trafficCoverage" class="muted">未归档交通参与者状态。</p>
      <p v-if="page.truncated || page.gapCount > 0" class="muted">
        {{ page.truncated ? '记录已截断。' : '' }}{{ page.gapCount > 0 ? `有 ${page.gapCount} 段缺帧。` : '' }}
      </p>
      <p v-if="!frame" class="muted">此归档没有可展示的自车帧。</p>
      <template v-else>
        <div class="actions">
          <AwButton size="small" :disabled="loading || page.fromFrame <= 0" @click="load(page.fromFrame - 1)">上一帧</AwButton>
          <AwButton size="small" :disabled="loading || page.fromFrame + 1 >= page.totalFrames" @click="load(page.fromFrame + 1)">下一帧</AwButton>
          <span>{{ page.fromFrame + 1 }} / {{ page.totalFrames }} 帧</span>
        </div>
        <dl class="values">
          <dt>原生帧号</dt><dd>{{ frame.frame }}</dd>
          <dt>原生仿真时间</dt><dd>{{ display(frame.simulationTime) }} s</dd>
          <dt>网关步进耗时</dt><dd>{{ display(frame.wallStepMs, 2) }} ms</dd>
          <template v-if="frame.ego">
            <dt>自车 ID</dt><dd>{{ frame.ego.actorId }}</dd>
            <dt>世界位置 X / Y / Z</dt><dd>{{ vector(frame.ego.x, frame.ego.y, frame.ego.z) }} m</dd>
            <dt>俯仰 / 航向 / 横滚</dt><dd>{{ vector(frame.ego.pitch, frame.ego.yaw, frame.ego.roll) }} °</dd>
            <dt>世界线速度 X / Y / Z</dt><dd>{{ vector(frame.ego.vx, frame.ego.vy, frame.ego.vz) }} m/s</dd>
            <dt>世界加速度 X / Y / Z</dt><dd>{{ vector(frame.ego.ax, frame.ego.ay, frame.ego.az) }} m/s²</dd>
            <dt>角速度 X / Y / Z</dt><dd>{{ vector(frame.ego.wx, frame.ego.wy, frame.ego.wz) }}（CARLA 接口原值）</dd>
          </template>
          <template v-else><dt>自车状态</dt><dd>缺测</dd></template>
          <BodyVelocityReadout v-if="page.bodyVelocityAngles?.[0]" :sample="page.bodyVelocityAngles[0]" :clock="frame" />
          <dt>本帧推进指令</dt>
          <dd v-if="frame.control">{{ frame.control.source === 'algorithm' ? '算法' : '外部指令' }}
            · 油门 {{ display(frame.control.throttle) }} · 转向 {{ display(frame.control.steer) }} · 制动 {{ display(frame.control.brake) }}
          </dd>
          <dd v-else>无本帧指令记录</dd>
          <template v-if="algorithm">
            <dt>外部算法</dt><dd>{{ algorithmLabels[algorithm.state] }}<template v-if="algorithm.reason"> · {{ algorithm.reason }}</template></dd>
            <template v-if="algorithm.state === 'applied'">
              <dt>算法输入帧</dt><dd>{{ observation?.frame }} · {{ display(observation?.simulationTime) }} s</dd>
              <dt>输入样本 SHA-256</dt>
              <dd><div v-for="sample in algorithm.inputSensors" :key="sample.kind">{{ sensorLabels[sample.kind] }} · {{ sample.sha256 }}</div></dd>
              <dt>规划路径</dt><dd>{{ algorithm.plan?.length ?? '—' }} 个返回点</dd>
            </template>
          </template>
        </dl>
      </template>
    </template>
  </section>
</template>

<style scoped>
.carla-replay { min-width: 0; display: grid; gap: 8px; }
.actions { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.values { display: grid; grid-template-columns: minmax(110px, max-content) minmax(0, 1fr); gap: 4px 12px; margin: 0; font-size: 13px; }
.values dd { margin: 0; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
.values dt, .muted { color: var(--aw-color-text-secondary); }
.muted, .error { margin: 0; }
.error { color: var(--aw-color-danger); }
.collision-events { max-height: 10rem; overflow: auto; margin: 4px 0; padding-inline-start: 1.5rem; }
</style>
