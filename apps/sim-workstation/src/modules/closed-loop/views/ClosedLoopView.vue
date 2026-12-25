<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import AdminPageContainer from '../../../app/layout/AdminPageContainer.vue'
import { AwButton, AwEmpty, AwInput, AwPanel, AwSelect, AwStatusTag, AwTable, confirmDialog } from '../../../shared/components'
import { actionBlockedReason, createClosedLoopMonitor, numberText, runStateLabels, type RunAction } from '../models/runtime'
import { api } from '../api/index'
import { type ManagedResource } from '../../resource-library/contracts/index'
import DynamicsProfileSelect from '../../resource-library/views/DynamicsProfileSelect.vue'
import type { DynamicsBinding } from '../../resource-library/nativeMass'

defineProps<{ embedded?: boolean }>()
const monitor = createClosedLoopMonitor()
const { engine, selected, state, scenarios, error, stateError, loading, busy, observedAt, readRttMs,
  report, reportError, reportLoading } = monitor
const scenarioId = ref(''), npcCount = ref<string | number>(4), seed = ref<string | number>(42), inspectId = ref('')
const dynamicsResources = ref<ManagedResource[]>([]), dynamicsLoading = ref(false)
const dynamicsBinding = ref<DynamicsBinding | null>(null)
async function loadDynamics() {
  dynamicsLoading.value = true
  try { dynamicsResources.value = (await api.listResources('vehicle')).resources }
  catch { dynamicsResources.value = [] } finally { dynamicsLoading.value = false }
}
const sourceLabel = computed(() => !engine.value ? '来源未确认' : '真实引擎数据')
const actionNames: Record<RunAction, string> = { start: '运行', pause: '暂停', resume: '恢复', stop: '停止', retry: '重新校验' }
const actions: RunAction[] = ['start', 'pause', 'resume', 'stop', 'retry']
const historyRows = computed(() => (selected.value?.history ?? []).map((h, i) => ({ id: i, state: runStateLabels[h.state] ?? h.state, reason: h.reason, at: h.at })))
const createBlocked = computed(() => busy.value || !dynamicsBinding.value || !engine.value?.connected || (!!engine.value.runRecord && !['COMPLETED', 'STOPPED', 'FAILED', 'CREATED'].includes(engine.value.runRecord.state)))
const reportCanRead = computed(() => !!engine.value?.runRecord?.runId && (engine.value.connected || engine.value.adapter === 'carla-gateway'))
const currentReport = computed(() => report.value && report.value.runId === engine.value?.runRecord?.runId && report.value.source === engine.value?.adapter ? report.value : null)

async function doAction(action: RunAction) {
  if (actionBlockedReason(action, engine.value, selected.value, busy.value)) return
  if (['start', 'stop', 'retry'].includes(action)) {
    const agreed = await confirmDialog({ title: `${actionNames[action]}当前 Run`, message: `${actionNames[action]}将调用当前引擎执行。Run：${selected.value?.runId ?? selected.value?.id}。是否继续？` })
    if (!agreed) return
  }
  await monitor.perform(action)
}
async function doCreate() {
  if (createBlocked.value) return
  const agreed = await confirmDialog({ title: '创建并初始化 Run', message: '将绑定选定场景并初始化当前引擎，可能创建车辆及传感器；不会自动开始行驶。是否继续？' })
  if (agreed) await monitor.createRun(scenarioId.value, Number(npcCount.value), Number(seed.value), dynamicsBinding.value)
}
onMounted(() => { void monitor.mount(); void loadDynamics() })
onUnmounted(() => monitor.dispose())
</script>

<template>
  <component :is="embedded ? 'div' : AdminPageContainer" title="闭环运行" subtitle="场景初始化、运行控制与状态观测；运行结果由后端状态机确认">
    <div class="closed-loop" data-testid="closed-loop-view">
      <div class="page-actions">
        <AwStatusTag status="info" :label="sourceLabel" />
        <span>{{ engine?.connected ? '引擎已连接' : '引擎未连接' }} · 上次读取 {{ observedAt ?? '—' }}</span>
        <AwButton :loading="loading" data-testid="closed-loop-refresh" @click="monitor.refresh">刷新</AwButton>
        </div>
      <div v-if="error" class="error" role="alert" data-testid="closed-loop-error">{{ error }} <AwButton size="small" text @click="monitor.dismissError">关闭提示</AwButton></div>
      <p class="scope-note">本页不会自动连接或启动引擎。引擎内置驾驶与外部 AI 接入是不同能力；外部算法尚需在算法页面完成真实接入。</p>

      <div class="run-grid">
        <AwPanel title="初始化测试" subtitle="选择已保存场景，创建绑定快照的执行实例">
          <label>场景<AwSelect :model-value="scenarioId" :options="scenarios.map(s => ({ label: s.name, value: s.id }))" aria-label="闭环测试场景" @update:model-value="scenarioId = String($event ?? '')" /></label>
          <label>交通车辆数量（0–16）<AwInput v-model="npcCount" type="number" aria-label="闭环交通车辆数量" /></label>
          <label>随机种子<AwInput v-model="seed" type="number" aria-label="闭环随机种子" /></label>
          <DynamicsProfileSelect :resources="dynamicsResources" :model-value="dynamicsBinding"
            label="动力学档案（直创 Run 必须绑定）" :loading="dynamicsLoading"
            @update:model-value="dynamicsBinding = $event" />
          <AwButton variant="primary" :disabled="createBlocked || !scenarioId" :loading="busy" data-testid="closed-loop-create" @click="doCreate">创建并初始化 Run</AwButton>
          <p v-if="!loading && scenarios.length === 0" class="muted">暂无场景，请先到场景库创建并保存。</p>
        </AwPanel>
        <AwPanel title="执行实例" subtitle="查询历史记录只读；控制操作仅作用于当前活动 Run">
          <div class="run-query"><AwInput v-model="inspectId" placeholder="Run ID 或记录 ID" aria-label="查询运行记录" /><AwButton data-testid="closed-loop-inspect" @click="monitor.inspect(inspectId)">查询</AwButton><AwButton @click="monitor.selectCurrent">当前实例</AwButton></div>
          <template v-if="selected">
            <dl><div><dt>状态</dt><dd data-testid="closed-loop-run-state">{{ runStateLabels[selected.state] ?? selected.state }}</dd></div><div><dt>Run</dt><dd>{{ selected.runId ?? selected.id }}</dd></div><div><dt>场景 / 版本</dt><dd>{{ selected.scenarioName ?? selected.scenarioId ?? '未绑定' }} / {{ selected.version ?? '—' }}</dd></div><div><dt>后端原因</dt><dd>{{ selected.stateReason }}</dd></div></dl>
            <div class="page-actions"><AwButton v-for="action in actions" :key="action" :variant="action === 'start' ? 'primary' : 'default'" :disabled="!!actionBlockedReason(action, engine, selected, busy)" :title="actionBlockedReason(action, engine, selected, busy)" :data-testid="`closed-loop-${action}`" @click="doAction(action)">{{ actionNames[action] }}</AwButton></div>
          </template>
          <AwEmpty v-else description="当前没有 Run。选择场景并显式初始化后才可运行。" />
        </AwPanel>
      </div>

      <AwPanel title="当前引擎状态" subtitle="每2秒读取当前 Run 的状态；不将页面读取耗时命名为闭环延迟">
        <p v-if="stateError" class="error" role="alert">{{ stateError }}</p>
        <dl v-if="state" class="telemetry" data-testid="closed-loop-telemetry">
          <div><dt>数据帧</dt><dd>{{ numberText(state.frameId, 0) }}</dd></div><div><dt>仿真时间</dt><dd>{{ numberText(state.simulationTime) }} s</dd></div>
          <div><dt>控制模式</dt><dd>{{ state.controlMode ?? '—' }}</dd></div><div><dt>算法状态</dt><dd>{{ state.algorithm?.name ?? '—' }} / {{ state.algorithm?.status ?? '—' }}</dd></div>
          <div><dt>车辆速度</dt><dd>{{ numberText(state.ego?.speed) }} m/s</dd></div><div><dt>转向输入</dt><dd>{{ numberText(state.ego?.steer, 3) }}</dd></div>
          <div><dt>油门 / 制动</dt><dd>{{ numberText(state.ego?.throttle, 3) }} / {{ numberText(state.ego?.brake, 3) }}</dd></div><div><dt>安全状态</dt><dd>{{ state.emergency ? '紧急停车' : '未触发紧急停车' }}</dd></div>
        </dl>
        <AwEmpty v-else description="尚无可归属于当前 Run 的状态数据" />
        <dl class="telemetry"><div><dt>页面状态读取往返</dt><dd>{{ numberText(readRttMs) }} ms</dd></div><div><dt>实际网络传输速率</dt><dd>未测量</dd></div><div><dt>采集至算法 / 执行 / 页面分阶段延迟</dt><dd>未接入测量</dd></div></dl>
      </AwPanel>

      <AwPanel title="后端耗时统计" subtitle="显式读取当前后端已有统计，只有来源和 Run 一致时展示">
        <AwButton :loading="reportLoading" :disabled="!reportCanRead" data-testid="closed-loop-timing" @click="monitor.loadReport">读取统计</AwButton>
        <p v-if="reportError" class="error" role="alert">{{ reportError }}</p>
        <p v-if="currentReport?.measurementStatus === 'not_measured'" class="muted" role="status">当前 CARLA Run 的传感器精度尚无标定实测。</p>
        <dl v-if="currentReport?.timing" class="telemetry"><div><dt>后端步进平均计算耗时</dt><dd>{{ numberText(currentReport.timing.stepComputeMs?.meanMs) }} ms</dd></div><div><dt>后端已记录指令平均耗时</dt><dd>{{ numberText(currentReport.timing.commandLatencyMs?.meanMs) }} ms</dd></div><div><dt>指令统计样本</dt><dd>{{ numberText(currentReport.timing.commandLatencyMs?.count, 0) }}</dd></div></dl>
        <p class="muted">这些是后端既有统计口径，不能替代真实 AI 端到端延迟、渲染帧率或招标性能验收。</p>
      </AwPanel>
      <AwPanel title="状态转换记录"><AwTable :columns="[{ prop: 'state', label: '状态', width: 110 }, { prop: 'reason', label: '原因' }, { prop: 'at', label: '时间', width: 220 }]" :data="historyRows" row-key="id" aria-label="闭环状态转换记录" /></AwPanel>
    </div>
  </component>
</template>

<style scoped>
.closed-loop { display: flex; flex-direction: column; gap: var(--aw-space-lg); }
.page-actions, .run-query { display: flex; align-items: center; flex-wrap: wrap; gap: var(--aw-space-sm); }
.run-grid { display: grid; grid-template-columns: minmax(260px, .8fr) minmax(360px, 1.5fr); gap: var(--aw-space-lg); }
label { display: flex; flex-direction: column; gap: 6px; margin-bottom: 12px; color: var(--aw-color-text-secondary); }
dl { margin: 16px 0; } dl > div { display: flex; gap: 14px; margin: 10px 0; } dt { color: var(--aw-color-text-secondary); min-width: 95px; } dd { margin: 0; overflow-wrap: anywhere; }
.telemetry { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 8px 20px; }
.telemetry > div { display: block; padding: 8px 0; }.telemetry dd { margin-top: 8px; font-variant-numeric: tabular-nums; }
.error { color: var(--aw-color-danger); }.muted, .scope-note { color: var(--aw-color-text-secondary); line-height: 1.7; }.scope-note { margin: 0; } a { color: var(--aw-color-primary); }
@media (max-width: 950px) { .run-grid { grid-template-columns: 1fr; } }
</style>
