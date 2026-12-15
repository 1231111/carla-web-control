<script setup lang="ts">
import { computed } from 'vue'
import { describeFault } from '../../dashboard/models/sensorFault'
import type { SensorFaultCoverage, SensorFaultReceipt } from '../../simulation/models/sensorFaultEvidence'

const props = defineProps<{
  plan?: unknown; planHash?: string; coverage?: SensorFaultCoverage; receipt?: SensorFaultReceipt
  inputFrame?: number | null; stopped?: boolean
}>()
const labels = {
  'not-reached': '未到触发步',
  'no-effect': '已执行，未观察到预期变化',
  partial: '部分覆盖',
  unverified: '缺少可验证回执',
  verified: '注入执行已核验',
}
const description = computed(() => {
  const plan = props.coverage?.plan ?? props.plan
  if (!plan) return null
  try { return describeFault(plan) } catch { return null }
})
const mismatch = computed(() => {
  const c = props.coverage
  const current = props.receipt
  const digest = c?.planSha256 ?? props.planHash
  if (current && (!current.original || current.original.frame !== props.inputFrame || current.planSha256 !== digest)) return true
  if (c && props.planHash && c.planSha256 !== props.planHash) return true
  if (c?.status !== 'verified') return false
  const count = c.plan.length
  const blocked = c.plan.effect === 'drop' || c.plan.effect === 'failure'
  return !c.evidenceSha256 || c.scheduledSteps !== count || c.reachedSteps !== count
    || c.observedSteps !== count || c.missingSteps !== 0 || c.unchangedSteps !== 0
    || c.changedSteps !== (blocked ? 0 : count) || c.interceptedSteps !== (blocked ? count : 0)
    || c.safeStopSteps !== (blocked ? count : 0) || c.deliveredSteps !== (blocked ? 0 : count)
})
</script>

<template>
  <section v-if="plan || coverage || receipt" class="fault-evidence" data-testid="sensor-fault-evidence">
    <strong>算法输入故障注入</strong>
    <span v-if="!description">缺少有效计划，无法核验</span>
    <span v-else-if="mismatch">故障计划、帧或统计不一致，无法核验</span>
    <template v-else>
      <span>{{ description }}</span>
      <template v-if="coverage">
        <span>{{ labels[coverage.status] ?? labels.unverified }} · 计划 {{ coverage.scheduledSteps }} 步 ·
          到达 {{ coverage.reachedSteps ?? '—' }} · 回执 {{ coverage.observedSteps }} · 缺证 {{ coverage.missingSteps ?? '—' }}</span>
        <span>{{ coverage.plan.effect === 'delay' ? '交付延迟生效' : '输入改变' }} {{ coverage.changedSteps }} ·
          未改变 {{ coverage.unchangedSteps }} · 拦截 {{ coverage.interceptedSteps }} ·
          算法控制确认 {{ coverage.deliveredSteps }} · 全制动 {{ coverage.safeStopSteps }}</span>
      </template>
      <span v-else-if="stopped">归档覆盖证据缺失，无法核验</span>
      <span v-else>已配置，完整覆盖情况待停止后核验</span>
      <span v-if="receipt">输入帧 {{ receipt.original.frame }} · 第 {{ receipt.step }} 步 ·
        {{ receipt.original.bytes }} B → {{ receipt.injected ? receipt.injected.bytes + ' B' : '已拦截' }}</span>
      <span v-if="receipt?.source">冻结测量来源帧 {{ receipt.source.frame }}</span>
      <span v-if="receipt?.actualDelayMs !== undefined">实际延后 {{ receipt.actualDelayMs.toFixed(3) }} ms</span>
      <details v-if="coverage || receipt">
        <summary>核对 SHA-256</summary>
        <div>计划 {{ coverage?.planSha256 ?? receipt?.planSha256 }}</div>
        <div v-if="coverage?.evidenceSha256">执行证据 {{ coverage.evidenceSha256 }}</div>
        <div v-if="receipt">原始样本 {{ receipt.original.sha256 }}</div>
        <div v-if="receipt?.source">冻结来源样本 {{ receipt.source.sha256 }}</div>
        <div v-if="receipt?.injected">处理后样本 {{ receipt.injected.sha256 }}</div>
      </details>
      <span class="scope">仅作用于算法输入，保留原生数据流。覆盖统计不代表生产验收通过。</span>
    </template>
  </section>
</template>

<style scoped>
.fault-evidence { display: grid; gap: 4px; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
.scope { color: var(--aw-color-text-secondary); }
summary { cursor: pointer; }
</style>
