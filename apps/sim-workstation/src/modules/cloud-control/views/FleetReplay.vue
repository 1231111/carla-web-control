<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { api } from '../api/index'
import { AwButton, AwPanel } from '../../../shared/components'
import TrafficEvidence from '../../simulation/components/TrafficEvidence.vue'
import RunTimeline from '../../simulation/components/RunTimeline.vue'
import { checkPage, commands, injectionLabel, models, vehicles, type Bsm, type FleetReplay, type FleetRun } from '../models/fleet'

const props = defineProps<{ run: FleetRun }>()
const limit = 25
const page = shallowRef<FleetReplay>()
const selected = ref(0), start = ref(0), loading = ref(false), error = ref('')
const snapshot = computed(() => props.run.simulationSnapshot)
const config = computed(() => snapshot.value.executionConfig)
const frame = computed(() => page.value?.frames[selected.value])
let active: AbortController | undefined
async function load(index: number) {
  active?.abort()
  const owner = active = new AbortController()
  const run = props.run
  page.value = undefined
  loading.value = true
  error.value = ''
  start.value = index
  selected.value = 0
  try {
    const data = await api.fleetReplay(run.id, index, limit, owner.signal)
    if (!owner.signal.aborted) page.value = checkPage(data, run, index, limit)
  } catch (e) {
    if (!owner.signal.aborted) error.value = e instanceof Error ? e.message : String(e)
  } finally { if (!owner.signal.aborted) loading.value = false }
}
watch(() => props.run.id, () => { void load(0) }, { immediate: true })
onBeforeUnmount(() => active?.abort())
function bsmText(row: Bsm | null) {
  if (!row) return '未交付'
  return ['序号 ' + row.seq, row.timestampMs + ' ms', 'X ' + row.x + ' m', 'Y ' + row.y + ' m',
    row.speedMps + ' m/s', row.yawDeg + '°'].join(' · ')
}
function exportReport() {
  if (!props.run.report || !page.value) return
  const { id, taskId, report, reason, state, completedSteps } = props.run
  const { sha256, map, evaluation, scenarioVersionId, worldId, gatewayId, executionConfig } = snapshot.value
  const payload = { runId: id, taskId, report, reason, state, completedSteps, scenarioVersionId, worldId, gatewayId,
    map: { nativeName: map.nativeName, opendriveSha256: map.opendriveSha256 }, snapshotSha256: sha256,
    evaluationRule: evaluation.id, executionConfig, productionAccepted: false,
    ...(page.value.trafficCoverage ? { trafficCoverage: page.value.trafficCoverage } : {}) }
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }))
  link.download = 'fleet-report-' + id + '.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 0)
}
</script>

<template>
  <AwPanel title="四车协同报告" data-testid="fleet-report">
    <p>Run {{ run.id }} · {{ snapshot.map.nativeName }} · {{ snapshot.evaluation.id }}</p>
    <p>云控 {{ config.cloudControl.cloudVersion }} · 策略 {{ config.cloudControl.policyVersion }} · {{ injectionLabel(config.bsm) }}</p>
    <p>快照 SHA-256 {{ snapshot.sha256 }}</p>
    <div v-if="page?.report" class="facts">
      <strong>{{ page.report.complete ? '归档记录完整' : '归档记录不完整' }}</strong>
      <span>步数 {{ page.report.steps }} / {{ config.cloudControl.steps }}</span>
      <span>指令 {{ page.report.commands }}</span><span>确认 {{ page.report.acknowledged }}</span>
      <span>告警 {{ page.report.alerts }}</span>
      <span>{{ page.report.restored ? '世界恢复已确认' : '世界恢复未确认' }}</span>
      <AwButton size="small" @click="exportReport">导出报告摘要 JSON</AwButton>
    </div>
    <p v-else-if="!loading && !error">缺少完整报告，无法判定。</p>
    <template v-if="page?.report">
      <p v-if="config.bsm">报文{{ page.report.injectionChanged ? '发生变化' : '变化未确认' }} ·
        {{ page.report.anomalyDetected ? '已检测到异常' : '未确认检测到异常' }} ·
        {{ page.report.recovered ? '后续恢复正常调度' : '未确认恢复调度' }}</p>
      <p>帧归档 SHA-256 {{ page.report.framesSha256 }}</p>
      <div class="facts">
        <div v-for="v in page.report.vehicles" :key="v.vutId">
          <strong>{{ v.vutId }} · Actor {{ v.actorId ?? '—' }}</strong>
          <div>里程 {{ v.distanceM.toFixed(3) }} m</div>
          <div>速度 RMSE {{ v.speedRmseMps?.toFixed(3) ?? '—' }} m/s</div>
        </div>
      </div>
    </template>
    <p class="muted">隔离软件测试，记录完整性不代表协同策略验收或生产验收通过。</p>
    <RunTimeline :run-id="run.id" mode="multi-vut" />
    <TrafficEvidence :plan="config.trafficPlan" :coverage="page?.trafficCoverage" :measurement="frame?.trafficFrame"
      :preparation="page?.preparation?.trafficPreparation" :cleanup="page?.cleanup?.trafficCleanup"
      :clock-frame="frame?.frame" :pending="loading || !!error" fleet stopped />
    <div v-if="error" role="alert">{{ error }} <AwButton size="small" @click="load(start)">重读回放</AwButton></div>
    <p v-else-if="loading" role="status">正在核对逐车归档…</p>
    <p v-else-if="page?.total === 0">未记录有效的四车执行帧。</p>
    <template v-if="page && frame">
      <h3>各VUT协同调度指令捕获</h3>
      <nav aria-label="协同回放翻页">
        <AwButton size="small" :disabled="start === 0" @click="load(start - limit)">上一页</AwButton>
        <label>执行步 <select v-model.number="selected" aria-label="回放执行步">
          <option v-for="(item, index) in page.frames" :key="item.frame" :value="index">{{ item.step }} · 帧 {{ item.frame }}{{ item.injection ? ' · 注入' : '' }}{{ item.alerts.length ? ' · 告警' : '' }}</option>
        </select> / {{ page.total }}</label>
        <AwButton size="small" :disabled="start + limit >= page.total" @click="load(start + limit)">下一页</AwButton>
      </nav>
      <p>输入帧 {{ frame.inputFrame }} → 执行帧 {{ frame.frame }} · {{ frame.simulationTime.toFixed(3) }} s ·
        {{ frame.status === 'degraded' ? '已降级' : '正常调度' }}</p>
      <p v-if="frame.alerts.length" role="alert">本步告警 · {{ frame.alerts.join('、') }}</p>
      <section v-if="frame.injection" class="injection">
        <strong>合成注入回执 · {{ injectionLabel(frame.injection) }}</strong>
        <p>原始 BSM · {{ bsmText(frame.injection.before) }}</p>
        <p>注入后 BSM · {{ bsmText(frame.injection.after) }}</p>
      </section>
      <div class="scroll">
        <table aria-label="逐车指令与执行回执">
          <thead><tr><th>车辆 / Actor</th><th>调度与优先级</th><th>目标 / 实测 / 偏差 m/s</th><th>跟车 / 偏移 m</th>
            <th>油门 / 制动 / 转向</th><th>确认</th></tr></thead>
          <tbody>
            <tr v-for="v in frame.vehicles" :key="v.vutId">
              <th>{{ v.vutId }} / #{{ v.actorId }}</th>
              <td>{{ commands[v.command.action] }} · {{ v.command.priority }}</td>
              <td>{{ v.command.targetSpeedMps.toFixed(3) }} / {{ v.speedMps.toFixed(3) }} / {{ v.speedErrorMps.toFixed(3) }}</td>
              <td>{{ v.command.followingDistanceM }} / {{ v.command.routeOffsetM }}</td>
              <td>{{ v.control.throttle.toFixed(3) }} / {{ v.control.brake.toFixed(3) }} / {{ v.control.steer.toFixed(3) }}</td>
              <td>{{ v.acknowledged ? '已确认' : '未确认' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <details v-for="v in frame.vehicles" :key="v.vutId">
        <summary>{{ v.vutId }} · {{ models[config.cloudControl.blueprints[vehicles.indexOf(v.vutId)]] }} · {{ v.command.commandId }}</summary>
        <p>调度原因 {{ v.command.reason }} · 执行位置 X {{ v.x }} m / Y {{ v.y }} m</p>
        <p>原生 BSM · {{ bsmText(v.bsm) }}</p>
      </details>
    </template>
  </AwPanel>
</template>

<style scoped>
p, details, .injection { margin: 8px 0; line-height: 1.6; overflow-wrap: anywhere; }
.facts, nav { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
.facts, .injection { padding: 12px; border-left: 2px solid var(--aw-color-primary); background: var(--aw-color-panel-secondary); }
summary { cursor: pointer; }
.muted, th { color: var(--aw-color-text-secondary); }
[role=alert] { color: var(--aw-color-warning); }
.scroll { overflow-x: auto; }
select { font: inherit; background: var(--aw-color-panel); color: inherit; border: 1px solid var(--aw-color-border); padding: 6px; }
table { width: 100%; white-space: nowrap; border-collapse: collapse; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 10px; border-bottom: 1px solid var(--aw-color-border); }
</style>
