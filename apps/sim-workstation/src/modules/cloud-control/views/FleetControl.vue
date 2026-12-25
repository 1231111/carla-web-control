<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { api } from '../api/index'
import { ApiResponseError } from '../../../shared/http/index'
import { AwButton, AwPanel } from '../../../shared/components'
import { checkReadiness, checkRun, fleetStartBlocker, injectionLabel, models, states, vehicles, type FleetRun, type Readiness } from '../models/fleet'
import FleetReplay from './FleetReplay.vue'
import TrafficEvidence from '../../simulation/components/TrafficEvidence.vue'
import DynamicsEvidence from '../../resource-library/views/DynamicsEvidence.vue'

const props = defineProps<{ runId?: string; reportOnly?: boolean }>()
const world = shallowRef<Readiness>()
const run = shallowRef<FleetRun>()
const rows = shallowRef<FleetRun[]>([])
const busy = ref(false), error = ref(''), unavailable = ref(''), uncertain = ref(false), pendingStop = ref(false)
const config = computed(() => run.value?.simulationSnapshot.executionConfig)
const terminal = computed(() => run.value?.state === 'STOPPED' || run.value?.state === 'FAILED')
const startBlocker = computed(() => fleetStartBlocker({
  busy: busy.value, uncertain: uncertain.value, error: error.value,
  run: run.value, world: world.value, unavailable: unavailable.value,
}))
const canStart = computed(() => startBlocker.value === null)
const runSearch = ref('')
const visibleRows = computed(() => {
  const q = runSearch.value.trim().toLocaleLowerCase()
  return q ? rows.value.filter(r => r.id.toLocaleLowerCase().includes(q) || states[r.state].includes(q)) : rows.value
})
const canStop = computed(() => !busy.value && !uncertain.value && !pendingStop.value
  && run.value?.state === 'RUNNING' && run.value.stopRequested !== true)
let owner: AbortController | undefined
let timer: ReturnType<typeof setTimeout> | undefined
const message = (e: unknown) => e instanceof Error ? e.message : String(e)
function cancel() { owner?.abort(); clearTimeout(timer) }
onBeforeUnmount(cancel)
function accept(value: FleetRun, id: string, previous?: FleetRun) {
  const next = checkRun(value, id, previous?.simulationSnapshot)
  if (previous && (next.completedSteps < previous.completedSteps || next.state === 'CREATED' && previous.state === 'RUNNING')) {
    throw new Error('运行帧或状态回退，请只读对账')
  }
  run.value = next
  rows.value = [next, ...rows.value.filter(item => item.id !== id)]
  uncertain.value = next.state === 'UNKNOWN'
}
async function read(id = run.value?.id ?? props.runId, list = false) {
  cancel()
  const operation = owner = new AbortController()
  const { signal } = operation
  const previous = id === run.value?.id ? run.value : undefined
  if (!previous) {
    run.value = undefined
    pendingStop.value = uncertain.value = false
  }
  busy.value = true
  error.value = ''
  try {
    if (!props.reportOnly && list) {
      unavailable.value = ''
      world.value = undefined
      const [ready, history] = await Promise.allSettled([api.fleetReadiness(signal), api.fleetRuns(signal)])
      if (signal.aborted) return
      try {
        if (ready.status === 'rejected') throw ready.reason
        world.value = checkReadiness(ready.value)
      } catch (e) { unavailable.value = message(e) }
      if (history.status === 'rejected') throw history.reason
      rows.value = history.value.runs.map(item => checkRun(item))
      if (!id) id = rows.value.find(item => ['RUNNING', 'UNKNOWN'].includes(item.state))?.id ?? rows.value[0]?.id
    }
    if (!id) return
    const item = await api.fleetRun(id, signal)
    if (signal.aborted) return
    accept(item, id, previous ?? rows.value.find(row => row.id === id))
  } catch (e) {
    if (!signal.aborted) error.value = message(e)
  } finally {
    if (!signal.aborted) {
      busy.value = false
      if (!props.reportOnly && !error.value && (run.value?.state === 'RUNNING' || run.value?.state === 'UNKNOWN')) {
        timer = setTimeout(() => void read(), 750)
      }
    }
  }
}
async function act(action: 'start' | 'stop') {
  const before = run.value
  if (props.reportOnly || !before || !(action === 'start' ? canStart.value : canStop.value)) return
  cancel()
  const operation = owner = new AbortController()
  const { signal } = operation
  busy.value = true
  error.value = ''
  uncertain.value = true
  try {
    const result = await api.fleetAction(before.id, action, signal)
    if (signal.aborted) return
    if (result.state === 'CREATED') throw new Error('未收到执行状态变更回执')
    accept(result, before.id, before)
    pendingStop.value = action === 'stop'
    await read(before.id)
  } catch (e) {
    if (!signal.aborted) {
      error.value = message(e)
      if (e instanceof ApiResponseError && [400, 401, 403, 404, 409, 422].includes(e.status)) uncertain.value = false
    }
  } finally { if (!signal.aborted) busy.value = false }
}
watch(() => props.runId, id => { void read(id, !props.reportOnly) }, { immediate: true })
</script>

<template>
  <section class="fleet" data-testid="fleet-control">
    <AwPanel v-if="!reportOnly" title="隔离云控服务">
      <template #header-actions>
        <AwButton :disabled="busy" @click="read(run?.id ?? runId, true)">刷新服务与记录</AwButton>
      </template>
      <template v-if="world?.ready">
        <p>服务自检与空世界检查已通过 · {{ world.map.nativeName }} · 世界 {{ world.worldId }}</p>
        <p>{{ world.cloudVersion }} · {{ world.policyVersion }}</p>
      </template>
      <p v-else class="muted">{{ unavailable || world?.reason || (busy ? '正在读取服务状态…' : '未接入隔离云控服务') }}</p>
      <p class="muted">BSM 合成注入默认关闭，仅限隔离测试。</p>
      <p v-if="!world?.ready && !busy" class="next-step" data-testid="fleet-blocked-next">
        当前不能启动四车闭环。下一步：启动隔离云控服务与空世界后点「刷新服务与记录」；服务就绪前可先在工作站配置四车任务草稿，预检通过后生成待启动 Run。
      </p>
      <div class="actions">
        <RouterLink class="primary-link" :to="{ path: '/', query: { mode: 'multi-vut' } }">配置四车任务 →</RouterLink>
        <label v-if="rows.length">搜索 Run
          <input v-model="runSearch" type="search" placeholder="Run ID 或状态" aria-label="搜索四车 Run" data-testid="fleet-run-search" />
        </label>
        <label>四车 Run
          <select :value="run?.id ?? ''" :disabled="busy || !visibleRows.length || uncertain" aria-label="选择四车 Run"
            @change="read(($event.target as HTMLSelectElement).value)">
            <option value="" disabled>{{ rows.length ? (visibleRows.length ? '选择记录' : '无匹配记录') : '暂无记录' }}</option>
            <option v-for="r in visibleRows" :key="r.id" :value="r.id">{{ states[r.state] }} · {{ r.id }}</option>
          </select>
        </label>
        <span v-if="rows.length" class="muted">{{ visibleRows.length }} / {{ rows.length }} 条</span>
      </div>
      <p v-if="!rows.length && !busy" class="muted" data-testid="fleet-no-runs">
        暂无四车 Run。下一步：点「配置四车任务」选项目与四车车型、预检通过后，待启动 Run 会出现在这里。
      </p>
      <p v-else-if="rows.length && !visibleRows.length" class="muted">
        没有匹配的 Run。<button type="button" class="link-button" @click="runSearch = ''">清除搜索</button>
      </p>
    </AwPanel>
    <div v-if="error" role="alert">{{ error }} <AwButton :disabled="busy" @click="read(run?.id ?? runId, !reportOnly)">重读记录</AwButton></div>
    <p v-if="busy && !run" role="status">正在核对四车运行记录…</p>
    <AwPanel v-if="run && config" :title="'四车 Run · ' + states[run.state]">
      <p>{{ run.id }} · 完成 {{ run.completedSteps }} / {{ config.cloudControl.steps }} 步 · {{ injectionLabel(config.bsm) }}</p>
      <div class="actions">
        <span v-for="(v, i) in vehicles" :key="v">{{ v }} · {{ models[config.cloudControl.blueprints[i]] }}
          · 动力学冻结 v{{ config.dynamicsBinding?.vehicles[i]?.resourceVersion ?? '未绑定' }}</span>
      </div>
      <p v-if="run.reason">{{ run.reason }}</p>
      <TrafficEvidence v-if="!terminal" :plan="config.trafficPlan" :pending="uncertain || !!error" fleet />
      <DynamicsEvidence v-if="run.dynamicsReport || run.report?.dynamicsReport || run.dynamicsEvidence || run.report?.dynamicsEvidence"
        :evidence="run.dynamicsReport ?? run.report?.dynamicsReport ?? run.dynamicsEvidence ?? run.report?.dynamicsEvidence" />
      <p v-if="uncertain" role="alert">执行结果未知，禁止重复下发，请只读对账。</p>
      <p v-else-if="(pendingStop || run.stopRequested) && !terminal">停止请求已送达，等待回收与世界恢复确认。</p>
      <p v-if="!reportOnly && run.state === 'CREATED'">启动后由仿真运行时独占世界，创建四车并自动执行至计划末步。离开页面不会停止运行。</p>
      <p v-if="!reportOnly && run.state === 'CREATED' && startBlocker" class="next-step" data-testid="fleet-start-blocker">{{ startBlocker }}</p>
      <div class="actions">
        <template v-if="!reportOnly">
          <AwButton v-if="!terminal" variant="primary" :disabled="!canStart" data-testid="fleet-start" @click="act('start')">启动四车闭环</AwButton>
          <AwButton v-if="!terminal" variant="danger" :disabled="!canStop" data-testid="fleet-stop" @click="act('stop')">停止并回收</AwButton>
          <AwButton :disabled="busy" data-testid="fleet-refresh" @click="read()">只读对账</AwButton>
          <RouterLink v-if="terminal" :to="{ path: '/reports', query: { mode: 'multi-vut', runId: run.id } }">查看测评报告 →</RouterLink>
        </template>
        <RouterLink v-else :to="{ path: '/cloud-control', query: { runId: run.id } }">查看运行状态 →</RouterLink>
        <RouterLink :to="{ path: '/tasks', query: { select: run.taskId } }">查看绑定任务 →</RouterLink>
      </div>
    </AwPanel>
    <FleetReplay v-if="run && terminal && !error" :key="run.id" :run="run" />
  </section>
</template>

<style scoped>
.fleet { display: grid; min-width: 0; gap: var(--aw-space-md); font-size: 13px; overflow-wrap: anywhere; }
.actions { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; margin-top: 10px; }
p { margin: 6px 0; line-height: 1.6; }
a { color: var(--aw-color-info); }
.muted { color: var(--aw-color-text-secondary); }
.primary-link { font-weight: 600; }
.next-step { color: var(--aw-color-warning); }
.link-button { background: none; border: 0; padding: 0; color: var(--aw-color-info); cursor: pointer; font: inherit; }
input[type=search] { max-width: 75vw; padding: 6px; font: inherit; background: var(--aw-color-panel-secondary); color: inherit; border: 1px solid var(--aw-color-border); }
select { max-width: 75vw; padding: 6px; font: inherit; background: var(--aw-color-panel-secondary); color: inherit; border: 1px solid var(--aw-color-border); }
[role=alert] { color: var(--aw-color-warning); }
</style>
