<script setup lang="ts">
import { computed, inject, ref, watch } from 'vue'
import { RouterLink, routerKey, routeLocationKey } from 'vue-router'
import {
  chart, completeReport, curveCsv, metrics, replayLink, reportLink, retestLink, series,
  type BrakeReportData, type CurveKey,
} from '../models/brakeReport'
import DynamicsEvidence from '../../resource-library/views/DynamicsEvidence.vue'
import { brakeStatusLabel } from '../models/brakeReport'
import { ruleText, verdictLabel } from '../../evaluation/stores/evaluation'

const props = defineProps<{ report: BrakeReportData }>()
const router = inject(routerKey, null)
const route = inject(routeLocationKey, null)
const record = computed(() => completeReport(props.report))
const comparison = computed(() => {
  const c = props.report.comparison
  return record.value && c?.comparable && c.baselineRunId !== record.value.runId
    && metrics.every(({ key }) => Number.isFinite(c.baseline?.[key]) && Number.isFinite(c.delta?.[key]))
    ? c : null
})
const metric = ref<CurveKey>('speedKmh')
const plot = computed(() => record.value && chart(record.value, metric.value))
const index = ref(0)
const sample = computed(() => plot.value?.points[index.value - plot.value.start])
const exportError = ref('')
watch(plot, () => { index.value = record.value?.trigger ?? 0; exportError.value = '' }, { immediate: true })

function number(n?: number, signed = false) {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '—'
  return (signed && n > 0 ? '+' : '') + n.toFixed(2)
}
function download(kind: 'csv' | 'json') {
  const csv = kind === 'csv'
  if (csv && !record.value) return
  exportError.value = ''
  let url: string | undefined
  const a = document.createElement('a')
  try {
    const data = csv ? curveCsv(props.report.curve) : JSON.stringify(props.report, null, 2)
    url = URL.createObjectURL(new Blob([data], { type: csv ? 'text/csv;charset=utf-8' : 'application/json' }))
    a.href = url
    a.download = 'brake-' + (props.report.runId || 'incomplete') + '.' + kind
    document.body.appendChild(a)
    a.click()
  } catch {
    exportError.value = '导出失败，请核对浏览器下载权限。'
  } finally {
    a.remove()
    if (url) URL.revokeObjectURL(url)
  }
}
</script>

<template>
  <section class="brake-report" data-testid="brake-report" aria-label="60 km/h 紧急制动报告">
    <header>
      <strong>60 km/h 紧急制动</strong>
      <span v-if="record" class="done">仿真工况已完成 · CARLA {{ record.engine }} · {{ record.frames }} 帧</span>
      <span v-else-if="report.status === 'failed' || report.status === 'cancelled'" class="warning" role="alert">
        {{ brakeStatusLabel[report.status] }} · {{ report.reason }}
      </span>
      <span v-else class="warning" role="alert">工况未完成 · {{ report.reason || '缺少有效帧或控制回读' }}</span>
    </header>
    <div v-if="report.generalAssessment?.applicability === 'reference-only'" class="values">
      <p>通用评测仅供参考 · {{ report.generalAssessment.ruleVersion }} · {{ verdictLabel(report.generalAssessment.verdict) }}</p>
      <table v-if="report.generalAssessment.violations.length">
        <thead><tr><th>通用规则未通过项</th><th>实测值</th><th>规则要求</th></tr></thead>
        <tbody>
          <tr v-for="m in report.generalAssessment.violations" :key="m.metricId">
            <td>{{ m.name }}</td><td>{{ m.value ?? '—' }} {{ m.unit }}</td>
            <td>{{ ruleText(m.rule, m.threshold, m.unit) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p class="warning">缺少独立实车对照数据，无法判定实车精度。内置控制器的结果仅用于仿真诊断。</p>
    <div v-if="record && plot" class="analysis">
      <div class="values">
        <table>
          <thead>
            <tr><th>指标</th><th>本次</th><template v-if="comparison"><th>基准</th><th>变化量</th></template></tr>
          </thead>
          <tbody>
            <tr v-for="m in metrics" :key="m.key">
              <th scope="row">{{ m.label }} <small>{{ m.unit }}</small></th>
              <td>{{ number(record[m.key]) }}</td>
              <template v-if="comparison">
                <td>{{ number(comparison.baseline[m.key]) }}</td>
                <td>{{ number(comparison.delta[m.key], true) }}</td>
              </template>
            </tr>
            <tr v-if="record.readback?.massKg != null || comparison?.baseline.readback?.massKg != null">
              <th scope="row">质量回读 <small>kg</small></th><td>{{ number(record.readback?.massKg) }}</td>
              <template v-if="comparison">
                <td>{{ number(comparison.baseline.readback?.massKg) }}</td>
                <td>{{ number(record.readback?.massKg != null && comparison.baseline.readback?.massKg != null
                  ? record.readback.massKg - comparison.baseline.readback.massKg : undefined, true) }}</td>
              </template>
            </tr>
          </tbody>
        </table>
        <p v-if="comparison">变化量为本次值减去基准值。</p>
        <p>触发帧 {{ record.triggerFrame }} · 停车帧 {{ record.stopFrame }}</p>
        <details><summary>核对原生动力学回读和工况摘要</summary>
          <p>工况哈希 {{ record.conditions }}</p>
          <pre>{{ JSON.stringify(record.readback, null, 2) }}</pre>
          <template v-if="comparison"><p>基准回读</p><pre>{{ JSON.stringify(comparison.baseline.readback, null, 2) }}</pre></template>
        </details>
      </div>
      <div class="plot">
        <div class="controls" role="group" aria-label="切换曲线">
          <button v-for="(s, key) in series" :key="key" type="button" :aria-pressed="key === metric" @click="metric = key">
            {{ s.name }}
          </button>
        </div>
        <svg viewBox="0 0 564 174" role="img" :aria-label="plot.name + '随仿真时间变化，单位 ' + plot.unit">
          <g v-for="tick in plot.ticks" :key="tick.value">
            <line x1="50" x2="550" :y1="tick.y" :y2="tick.y" />
            <text x="42" :y="tick.y + 4" text-anchor="end">{{ tick.value }}</text>
          </g>
          <text x="50" y="164">{{ number(plot.xmin) }} s</text>
          <text x="550" y="164" text-anchor="end">{{ number(plot.xmax) }} s</text>
          <line class="trigger" :x1="plot.triggerX" :x2="plot.triggerX" y1="16" y2="142" />
          <line class="stop" :x1="plot.stopX" :x2="plot.stopX" y1="16" y2="142" />
          <polyline :points="plot.path" fill="none" :stroke="plot.color" stroke-width="2" />
          <circle v-if="sample" :cx="sample.x" :cy="sample.y" r="4" :fill="plot.color" />
        </svg>
        <input v-model.number="index" type="range" aria-label="按帧查看曲线" :min="plot.start" :max="plot.end" />
        <div class="controls">
          <button type="button" class="trigger" @click="index = record.trigger">制动触发</button>
          <button type="button" class="stop" @click="index = record.stop">停车</button>
          <output v-if="sample">帧 {{ sample.frame }} · {{ number(sample.t) }} s · {{ number(sample.value) }} {{ plot.unit }}</output>
        </div>
      </div>
    </div>
    <DynamicsEvidence v-if="report.dynamicsReport || report.dynamicsEvidence || report.dynamicsReceipts"
      :evidence="report.dynamicsReport ?? report.dynamicsEvidence" :legacy="report.dynamicsReceipts" />
    <p v-if="report.comparison && !comparison" class="warning" role="status">
      无法对比 · {{ !report.comparison.comparable ? report.comparison.reason : '基准或当前工况的对比数据不完整' }}
    </p>
    <p v-if="report.runId">本次 Run {{ report.runId }}</p>
    <p v-if="report.comparison?.baselineRunId">基准 Run
      <RouterLink v-if="router" :to="reportLink(report.comparison.baselineRunId)">{{ report.comparison.baselineRunId }}</RouterLink>
      <span v-else>{{ report.comparison.baselineRunId }}</span>
    </p>
    <div class="controls">
      <template v-if="router && report.runId">
        <RouterLink :to="replayLink(report.runId)">查看回放</RouterLink>
        <RouterLink v-if="route?.path !== '/reports' || route?.query.runId !== report.runId" :to="reportLink(report.runId)">测评报告</RouterLink>
        <RouterLink v-if="record" :to="retestLink(record.runId)" data-testid="brake-retest">从本次复测</RouterLink>
      </template>
      <button v-if="record" type="button" @click="download('csv')">导出曲线 CSV</button>
      <button type="button" @click="download('json')">导出工况 JSON</button>
      <span v-if="exportError" role="alert" class="warning">{{ exportError }}</span>
    </div>
  </section>
</template>

<style scoped>
.brake-report {
  display: grid; gap: 10px; padding-block: 14px; margin-block: 10px; min-width: 0;
  border-block: 1px solid var(--aw-color-border); color: var(--aw-color-text-primary);
  font-size: 13px; line-height: 1.55; overflow-wrap: anywhere; font-variant-numeric: tabular-nums;
}
header, .controls { display: flex; flex-wrap: wrap; gap: 6px 12px; align-items: center; }
strong { font-size: 15px; }
.analysis { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(390px, 100%), 1fr)); gap: 18px; }
.plot, .values { min-width: 0; }
.values { overflow: auto; }
table { width: 100%; text-align: right; border-collapse: collapse; white-space: nowrap; margin-bottom: 8px; }
th, td { padding: 7px 5px; border-bottom: 1px solid var(--aw-color-border); }
th:first-child { text-align: left; }
th, p, small { color: var(--aw-color-text-secondary); font-weight: 400; margin: 0; }
pre { max-height: 145px; overflow: auto; font-size: 12px; }
summary, button { cursor: pointer; }
summary, a { color: var(--aw-color-info); }
svg { display: block; width: 100%; max-height: 210px; }
text { fill: var(--aw-color-text-secondary); font-size: 13px; }
line { stroke: var(--aw-color-border); }
line.trigger, line.stop { stroke: currentColor; stroke-dasharray: 4 4; }
input[type=range] { width: 100%; margin: 0 0 8px; accent-color: var(--aw-color-primary); }
button { font: inherit; background: var(--aw-color-panel-secondary); border: 1px solid var(--aw-color-border);
  padding: 3px 8px; color: inherit; border-radius: 4px; }
button:hover, button[aria-pressed=true] { border-color: var(--aw-color-info); }
.warning, .trigger { color: var(--aw-color-warning); }
.done, .stop { color: var(--aw-color-success); }
</style>
