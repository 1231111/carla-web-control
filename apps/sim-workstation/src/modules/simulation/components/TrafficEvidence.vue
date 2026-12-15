<script setup lang="ts">
import { computed } from 'vue'
import { readTrafficEvidence, type TrafficEvidenceInput } from '../models/trafficEvidence'
import { trafficModels, trafficBehaviors } from '../models/trafficPlan'

const props = defineProps<TrafficEvidenceInput>()
const result = computed(() => {
  try { return { data: readTrafficEvidence(props) } }
  catch (e) { return { error: e instanceof Error ? e.message : '交通记录格式异常' } }
})
const evidence = computed(() => result.value.data)
const summary = computed(() => evidence.value?.coverage)
const labels = { verified: '完整覆盖', partial: '部分覆盖', unverified: '证据不足' }
</script>

<template>
  <section v-if="evidence || result.error" data-testid="traffic-evidence" class="traffic-evidence" aria-label="同场交通证据">
    <strong>同场交通 {{ fleet ? '· V1 基准，独立于四辆 VUT' : '' }}</strong>
    <span v-if="result.error" role="alert"> · 无法核验 · {{ result.error }}</span>
    <template v-else-if="evidence">
      <span> · {{ evidence.plan.actors.length }} 个参与者 · 种子 {{ evidence.plan.seed }}</span>
      <p v-if="pending" role="status">等待核对，暂不展示执行结果。</p>
      <template v-else>
        <p v-if="summary">归档 · {{ labels[summary.status] }} · 实测 {{ summary.observedFrames }} / {{ summary.expectedFrames ?? '—' }} 帧
          · 选中 {{ summary.selectedCount }} 个 · 激活 {{ summary.activeFrames }} 帧 · {{ summary.restored ? '已确认回收' : '未确认回收' }}
        </p>
        <p v-else-if="stopped" role="alert">未取得交通覆盖回执，无法确认行为是否执行。</p>
        <p v-else-if="!evidence.preparation && !evidence.frame">仅配置计划，尚无执行回执。</p>
        <p v-if="evidence.preparation">原生参与者已回读 · 初始帧 {{ evidence.preparation.frame }}</p>
        <p v-if="evidence.frame">原生帧 {{ evidence.frame.frame }} · 第 {{ evidence.frame.step }} 步 · 本步激活 {{ evidence.frame.actors.filter(a => a.active).length }} 个</p>
        <div v-for="{ spec, decision, actorId, sample, total } in evidence.rows" :key="spec.id" class="actor">
          <b>{{ spec.id }} · {{ trafficModels[spec.category].name }} · {{ trafficBehaviors[spec.behavior] }}</b>
          <span v-if="actorId"> · Actor #{{ actorId }}</span>
          <div>计划 {{ spec.distanceM }} m · {{ spec.speedMps }} m/s · 第 {{ spec.triggerStep }}–{{ spec.triggerStep + spec.durationSteps - 1 }} 步 · {{ spec.probabilityPct }}%
            <span v-if="decision"> · 抽样 {{ decision.draw }} · {{ decision.selected ? '选中' : '未选中' }}</span>
          </div>
          <div v-if="sample">{{ sample.active ? '窗口激活' : '窗口未激活' }} · 实测 X / Y {{ sample.x.toFixed(2) }} / {{ sample.y.toFixed(2) }} m
            · {{ sample.speedMps.toFixed(2) }} m/s · 航向 {{ sample.yawDeg.toFixed(2) }}°</div>
          <div v-if="total">激活 {{ total.activeSteps }} / {{ total.expectedActiveSteps }} 步
            <span v-if="total.selected && !total.activeSteps"> · {{ summary?.expectedFrames != null && summary.expectedFrames < spec.triggerStep ? '未到触发步' : '未观察到激活' }}</span>
          </div>
        </div>
        <p v-if="evidence.cleanup">制动与清理回读 · 第 {{ evidence.cleanup.frame }} 帧 · 连续两帧确认移除</p>
        <details><summary>蓝图与摘要</summary>
          <div v-for="actor in evidence.plan.actors" :key="actor.id">{{ actor.id }} · {{ actor.blueprint }}</div>
          <div v-if="planHash || summary">计划 SHA-256 {{ planHash || summary?.planSha256 }}</div>
          <div v-if="summary?.evidenceSha256">证据 SHA-256 {{ summary.evidenceSha256 }}</div>
        </details>
        <small>仅核对隔离仿真中的触发窗口和回执，不代表生产验收通过。</small>
      </template>
    </template>
  </section>
</template>

<style scoped>
.traffic-evidence { margin: 8px 0; padding: 8px 10px; font-size: 12px; line-height: 1.55; overflow-wrap: anywhere;
  background: var(--aw-color-panel-secondary); border-left: 2px solid var(--aw-color-info); }
.actor, p { margin: 5px 0; }
.actor { border-top: 1px solid var(--aw-color-border); padding-top: 4px; }
summary { cursor: pointer; color: var(--aw-color-info); }
small { color: var(--aw-color-text-secondary); font-size: 12px; }
[role=alert] { color: var(--aw-color-warning); }
</style>
