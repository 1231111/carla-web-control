<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import type { AssetResolution } from '../contracts/index'
import { scenePreparation, checkedSceneReadiness } from '../models/scenePreparation'
import { examApi, type SceneExecutionReadiness } from '../../algorithms/api/index'
const props = defineProps<{ detail: AssetResolution; archived?: boolean }>()
const summary = computed(() => scenePreparation(props.detail))
const reading = ref(false), error = ref(''), receipt = shallowRef<SceneExecutionReadiness>()
function blockerReason(issue: SceneExecutionReadiness['checks'][number]) {
  let reason = issue.message.trim()
  for (const separator of ['：', ':']) {
    if (reason.startsWith(issue.code + separator)) reason = reason.slice(issue.code.length + 1).trim()
  }
  return reason.split(/(?:[；;]\s*)?下一步\s*[:：]/, 1)[0]!.trim()
}
let controller: AbortController | undefined
function reset() { controller?.abort(); receipt.value = undefined; error.value = ''; reading.value = false }
async function inspect() {
  if (!summary.value?.canInspect || reading.value) return
  reset(); const owner = controller = new AbortController(), target = props.detail
  reading.value = true
  try {
    const value = await examApi.scenarioPreflight(target.id, String(target.version), owner.signal)
    if (!owner.signal.aborted) receipt.value = checkedSceneReadiness(value, target)
  } catch (cause) { if (!owner.signal.aborted) error.value = cause instanceof Error ? cause.message : '正式资格检查失败' }
  finally { if (!owner.signal.aborted) reading.value = false }
}
watch(() => props.detail, reset)
onBeforeUnmount(reset)
</script>
<template>
  <section v-if="summary" class="preparation" aria-label="测试场景准备核对">
    <h3>核对测试场景</h3><dl><template v-for="row in summary.rows" :key="row.label"><dt>{{ row.label }}</dt><dd>{{ row.value }}</dd></template></dl>
    <p :title="summary.roadIdentity">道路原件身份可悬停核对；环境和附着系数仅为档案记录，实际生效须运行回读。</p>
    <ul v-if="summary.actors.length" aria-label="场景参与者"><li v-for="actor in summary.actors" :key="actor.identity" :title="actor.identity">
      {{ actor.name }} · {{ actor.role }} · {{ actor.speed }} · {{ actor.routeCount === null ? '路线未提供' : actor.routeCount + ' 个路线点' }}</li></ul>
    <ul v-if="summary.events.length" aria-label="场景事件"><li v-for="row in summary.events" :key="row.identity" :title="row.identity">事件：{{ row.name }} · {{ row.kind }}</li></ul>
    <ul v-if="summary.rules.length" aria-label="场景判定规则"><li v-for="row in summary.rules" :key="row.identity" :title="row.identity">规则：{{ row.name }} · {{ row.metric }}</li></ul>
    <p>{{ summary.reason }}</p>
    <button v-if="summary.canInspect" type="button" data-testid="prepare-check" :disabled="reading" @click="inspect">{{ reading ? '读取资格回执…' : '检查这个版本的正式资格' }}</button>
    <p v-if="summary.canInspect && !receipt && !reading && !error">请先检查这个精确版本的场景前置资格；通过后可进入考试核对同一版本。</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="receipt" role="status">{{ receipt.readyToFreeze ? '场景前置检查通过；冻结时仍重新核验。' : '场景正式资格阻断；任务未冻结。' }}</p>
    <ul v-if="receipt?.checks.length"><li v-for="issue in receipt.checks" :key="issue.code + issue.field" data-testid="prepare-blocker" :title="issue.code + ' · ' + issue.field">
      {{ blockerReason(issue) }}<br />下一步：{{ issue.nextStep }}</li></ul>
    <RouterLink v-if="receipt?.readyToFreeze && summary.examTarget && !archived" data-testid="prepare-exam" :to="summary.examTarget" class="next-step">进入考试核对这个版本</RouterLink>
    <p>尚未完成算法、资源与运行预检；本页检查不会冻结任务、启动 Run 或授予生产资格。</p>
  </section>
</template>
<style scoped>
.preparation{margin:20px 0;font-size:12px;line-height:1.8;color:var(--aw-color-text-secondary)}h3{font-size:14px;color:var(--aw-color-text-primary)}dl{display:grid;grid-template-columns:90px 1fr;gap:8px 16px}dd{margin:0}ul{padding-left:18px}button,.next-step{display:inline-block;border:0;border-radius:9px;padding:9px 13px;background:rgb(100 153 125 / 12%);color:var(--aw-color-text-primary);font:inherit;cursor:pointer;text-decoration:none}[role=alert]{color:var(--aw-color-warning)}
</style>
