<script setup lang="ts">
/** 全参数动力学证据：逐轮展开 原始/目标/回读/恢复 表格（中文名+单位）。
 * 新证据走 dynamicsEvidence 参数行；旧质量回执兼容渲染为质量行+逐帧。 */
import { computed } from 'vue'
import {
  dynamicsReportSummary, formatDynamicsEvidenceValue, parseDynamicsEvidence,
  type MassReceipts,
} from '../nativeMass'

const props = defineProps<{
  evidence?: unknown
  legacy?: MassReceipts | null
  title?: string
}>()
const rounds = computed(() => parseDynamicsEvidence(props.evidence, props.legacy))
const summary = computed(() => dynamicsReportSummary(props.evidence))
const totalRows = computed(() => rounds.value.reduce((sum, round) => sum + round.rows.length, 0))
const drift = computed(() => rounds.value.some(round => round.driftDetected))
const legacyInit = computed(() => props.legacy?.initialize)
</script>

<template>
  <section v-if="rounds.length || summary" class="dynamics-evidence" data-testid="dynamics-evidence">
    <h4>{{ title ?? '动力学参数证据' }} · {{ totalRows }} 项参数
      <span v-if="legacyInit">· {{ legacyInit.blueprintId }} · 资源 {{ legacyInit.resourceId }} v{{ legacyInit.resourceVersion }}</span>
      <span v-if="drift" class="drift">· 检出漂移</span>
    </h4>
    <p v-if="summary" class="hint" data-testid="dynamics-report-status">
      报告状态：{{ summary.label }}<template v-if="summary.note"> · {{ summary.note }}</template>
    </p>
    <details v-for="(round, index) in rounds" :key="round.id" :open="index === 0"
      data-testid="dynamics-evidence-round">
      <summary>{{ round.label }} · {{ round.rows.length }} 项参数
        <span v-if="round.driftDetected" class="drift">· 检出漂移</span></summary>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>参数</th><th>单位</th><th>原始</th><th>目标</th><th>回读</th><th>恢复</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in round.rows" :key="row.key">
              <td>{{ row.label }}<small>{{ row.key }}</small></td>
              <td>{{ row.unit || '—' }}</td>
              <td>{{ formatDynamicsEvidenceValue(row.original) }}</td>
              <td>{{ formatDynamicsEvidenceValue(row.target) }}</td>
              <td>{{ formatDynamicsEvidenceValue(row.readback) }}
                <small v-if="row.readbackMatched === false" class="drift">与目标不一致</small></td>
              <td>{{ formatDynamicsEvidenceValue(row.restored) }}
                <small v-if="row.restoredMatched === false" class="drift">与原始不一致</small></td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="round.frames?.length" class="frames">
        逐帧回读<span v-for="frame in round.frames" :key="frame.frame">
          · 帧 {{ frame.frame }} {{ frame.readbackMassKg }} kg</span>
      </p>
    </details>
    <p v-if="legacyInit && !legacy?.stop && legacyInit.state === 'applied'" class="hint">
      尚无停止恢复回执
    </p>
  </section>
</template>

<style scoped>
.dynamics-evidence { display: grid; gap: 6px; font-size: 12.5px; font-variant-numeric: tabular-nums; }
h4 { margin: 0; font-size: 13px; }
details { border: 1px solid var(--aw-color-border, var(--bench-line, #33414a)); border-radius: 4px; padding: 6px 10px; }
summary { cursor: pointer; font-weight: 600; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; margin-top: 6px; }
th, td { text-align: left; padding: 5px 7px; border-bottom: 1px solid var(--aw-color-border, var(--bench-line, #33414a)); vertical-align: top; }
th { font-size: 11px; color: var(--aw-color-text-secondary); }
td small { display: block; color: var(--aw-color-text-secondary); font-size: 11px; }
.drift { color: var(--aw-color-warning, #d8a13a); }
.frames, .hint { margin: 4px 0 0; color: var(--aw-color-text-secondary); line-height: 1.6; }
</style>
