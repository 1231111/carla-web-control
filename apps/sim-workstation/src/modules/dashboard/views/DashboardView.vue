<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAppStore } from '../../../app/stores/app'
import { recordLabels, searchKeys, useCatalogue } from '../../../app/stores/catalogue'
import BenchIcon from '../../../app/layout/BenchIcon.vue'
import { runStateLabels } from '../../closed-loop/models/runtime'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import BenchViewport from './BenchViewport.vue'
import BenchInspector from './BenchInspector.vue'
import BenchDeck from './BenchDeck.vue'
import BenchMonitor from './BenchMonitor.vue'
import ParticipantChain from './ParticipantChain.vue'
import BenchStatusPanel from './BenchStatusPanel.vue'
import type { ExecutionMode } from '../../requirements/models/capabilityRegistry'

const catalogue = useCatalogue()
const app = useAppStore()
const live = useLiveEngineStore()
const route = useRoute()
const router = useRouter()
const viewport = ref<InstanceType<typeof BenchViewport>>()
const inspector = ref(false)
const sensors = ref(false)
const monitor = ref<HTMLElement>()
const dashboard = ref<HTMLElement>()
const monitoring = computed(() => route.query.panel === 'monitor')
const mode = ref<ExecutionMode>(route.query.mode === 'multi-vut' ? 'multi-vut' : 'single-ai')
const source = computed(() => !live.status ? '等待真实会话状态' : live.status.connected ? '真实引擎会话' : '真实引擎未连接')
const error = computed(() => {
  if (/Failed to fetch|NetworkError|Load failed/i.test(live.lastError)) return '暂时无法读取引擎状态，请检查仿真服务。'
  if (live.lastError) return live.lastError
  if (live.status && live.wsState && live.wsState !== 'open') return '实时通道暂不可用，显示最近一次观测'
  return ''
})
const run = computed(() => app.runState === 'idle' ? '无活动 Run' : app.runState ? runStateLabels[app.runState] : '运行状态待核验')
const task = computed(() => catalogue.tasks.items?.find(item => app.run && item.runIds?.some(id => id === app.run?.id || id === app.run?.runId)))
const map = computed(() => String(live.status?.connected && live.status.current_map || '').split('/').pop() || '地图待核验')
const vehicle = computed(() => {
  const type = live.status?.connected && live.status.ego?.type
  if (!type) return '车型待核验'
  return type === 'vehicle.tesla.model3' ? 'Tesla Model 3' : String(type).replace(/^vehicle\./, '')
})
const model = computed(() => {
  if (!app.run) return '暂无运行绑定'
  const { algorithmVersionId: id, algorithmVersion: version } = app.run
  if (!id) return '未绑定'
  // Only name a registered version if it matches the immutable Run snapshot.
  const match = catalogue.algorithms.items?.find(row => row.id === id && row.detail === 'v' + version)
  return match ? match.name + ' · ' + match.detail : id
})
const steps = [
  ['创建测试任务', '/tasks?create=1'], ['选择场景与模型', '/scenarios'], ['平台调度执行', '/tasks'],
  ['加载数据闭环执行', '/sim-workstation'], ['输出测评报告', '/reports'],
]
const counts = ['projects', ...searchKeys] as const
function onShortcut(event: KeyboardEvent) {
  if (event.altKey || event.ctrlKey || event.metaKey || event.isComposing || event.repeat || event.defaultPrevented) return
  if ((event.target as HTMLElement)?.closest?.('input,textarea,select,[contenteditable],[role="dialog"]')) return
  if (event.key.toLowerCase() === 'f') void viewport.value?.fullscreen()
  else if (event.key.toLowerCase() === 'r') void router.push('/reports')
  else if (event.key === 'Escape' && !document.fullscreenElement) {
    if (inspector.value) inspector.value = false
    else if (monitoring.value) void router.push('/')
    else sensors.value = false
  }
}
async function showMonitor(open: boolean) {
  await nextTick()
  if (open) monitor.value?.scrollIntoView?.({ block: 'nearest' })
  else dashboard.value?.scrollTo?.({ top: 0 })
}
watch(monitoring, showMonitor)
onMounted(() => {
  catalogue.refresh()
  if (monitoring.value) void showMonitor(true)
  window.addEventListener('keydown', onShortcut)
})
onBeforeUnmount(() => {
  catalogue.clear()
  window.removeEventListener('keydown', onShortcut)
})
</script>

<template>
  <div ref="dashboard" class="dashboard" data-testid="dashboard-view">
    <div class="console">
      <div class="console-bar">
        <RouterLink class="session" :to="task ? { path: '/tasks', query: { select: task.id } } : '/tasks'">
          <i :class="{ online: live.connected && live.wsState === 'open' }" />
          <strong>{{ task?.name || (app.run ? '平台运行记录' : '当前仿真会话') }}</strong>
          <small>{{ app.run?.engine || source }}</small>
        </RouterLink>
        <div class="summary">
          <span>场景 <b>{{ map }}</b></span>
          <span>车辆 <b>{{ vehicle }}</b></span>
          <span :title="model">模型 <b>{{ model }}</b></span>
          <span>天气 <b>底部槽位配置</b></span>
        </div>
        <div class="observations">
          <RouterLink class="run" :class="{ active: app.runState === 'RUNNING' }" :to="monitoring ? '/' : '/?panel=monitor'">{{ run }}</RouterLink>
          <span>帧 #{{ live.status?.connected ? live.status.frame_id ?? '—' : '—' }}</span>
        </div>
        <div class="actions">
          <button class="tool" :aria-expanded="inspector" @click="inspector = !inspector">检查器</button>
          <button class="tool" :aria-expanded="sensors" data-testid="toggle-sensors" @click="sensors = !sensors">传感器小窗</button>
          <button class="tool" aria-label="全屏视口" title="全屏视口 (F)" @click="viewport?.fullscreen()"><BenchIcon name="fullscreen" /></button>
          <RouterLink class="tool primary" to="/sim-workstation" data-testid="dashboard-open-workstation"><BenchIcon name="monitor" />进入工作站</RouterLink>
        </div>
      </div>
      <nav class="steps" aria-label="闭环测试任务生命周期">
        <RouterLink v-for="([label, path], index) in steps" :key="label" :to="path"
          :class="{ current: index === 3 && (app.runState === 'RUNNING' || app.runState === 'PAUSED') }">
          <b>{{ index + 1 }}</b>{{ label }}
        </RouterLink>
      </nav>
      <p v-if="error" class="error" role="status">{{ error }}</p>
      <div class="console-grid" :class="{ inspect: inspector }">
        <BenchViewport ref="viewport" :sensors="sensors">
          <BenchDeck :vehicle="vehicle" :map="map" :model="model" @mode-change="mode = $event" />
        </BenchViewport>
        <BenchInspector v-if="inspector" @collapse="inspector = false" />
      </div>
      <BenchStatusPanel :mode="mode" :vehicle="vehicle" />
      <div class="chain-wrap"><ParticipantChain :mode="mode" /></div>
      <nav class="session-info" aria-label="仿真工具">
        <RouterLink :to="monitoring ? '/' : '/?panel=monitor'" :aria-expanded="monitoring"><BenchIcon name="activity" />{{ monitoring ? '收起监控' : '运行监控' }}</RouterLink>
        <RouterLink to="/scenario-editor"><BenchIcon name="scene" />场景编辑</RouterLink>
        <RouterLink to="/scenario-editor?panel=replay"><BenchIcon name="monitor" />回放分析</RouterLink>
        <RouterLink to="/reports"><BenchIcon name="data" />报告与证据</RouterLink>
        <RouterLink to="/resources">资源监控 ↗</RouterLink>
      </nav>
      <div v-if="monitoring" ref="monitor" class="monitor"><BenchMonitor /></div>
    </div>
    <section class="overview" aria-label="业务记录概览">
      <RouterLink v-for="key in counts" :key="key" :to="'/' + key" :data-testid="'overview-' + key">
        {{ recordLabels[key] }} <strong>{{ catalogue[key].items?.length ?? '—' }}</strong>
        <small v-if="catalogue[key].error" class="error">读取失败 · {{ catalogue[key].error }}</small>
        <small v-else-if="catalogue[key].loading">读取中…</small>
      </RouterLink>
      <button class="tool" data-testid="dashboard-refresh" :disabled="catalogue.loading" @click="catalogue.refresh()"><BenchIcon name="refresh" />刷新概览</button>
    </section>
  </div>
</template>

<style scoped>
.dashboard { overflow: auto; padding: 14px 18px 28px; min-height: 0; flex: 1; }
.console { background: #141617; border: 1px solid var(--bench-edge); border-radius: 10px; }
.console-bar, .session, .summary, .observations, .actions, .tool, .steps a, .session-info, .session-info a, .overview, .overview a {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.console-bar { padding: 10px 12px; gap: 10px 12px; background: #1a1d1e; border-radius: 10px 10px 0 0; }
.session { color: inherit; min-height: 28px; max-width: 100%; }
.session strong, .summary b { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; max-width: 190px; }
.session small, .observations span { font: 11.5px var(--bench-mono); color: var(--bench-muted); }
.session i { height: 8px; width: 8px; margin: 0 3px 0 1px; background: var(--bench-muted); border-radius: 50%; }
.session i.online { background: var(--aw-color-primary); box-shadow: 0 0 0 3px #35d07f38; }
.summary { gap: 6px; }
.summary a, .summary span, .run { display: flex; align-items: center; gap: 4px; font-size: 11.5px; color: var(--aw-color-text-secondary);
  background: #222526; border: 1px solid var(--bench-line); border-radius: 18px; padding: 3px 10px; }
.summary b { color: var(--aw-color-text-primary); max-width: 130px; }
.observations { margin-left: auto; gap: 12px; }
.observations span { color: var(--aw-color-text-secondary); min-width: 80px; }
.run { padding: 2px 9px; background: transparent; border-color: var(--bench-edge); }
.run.active, .tool[aria-expanded=true] { color: #8fe6b6; background: #35d07f14; border-color: #35d07f66; }
.tool { gap: 6px; height: 30px; cursor: pointer; padding: 0 10px; background: var(--aw-color-panel-secondary); color: var(--aw-color-text-primary);
  border: 1px solid var(--bench-edge); border-radius: 6px; font-size: 12px; font-weight: 550; }
.tool:hover, .run:hover, .summary a:hover { border-color: #35d07f90; }
.tool:disabled { opacity: .65; cursor: wait; }
.tool.primary { background: var(--aw-color-primary); color: #09180e; font-weight: 700; height: 34px; padding: 0 14px; }
.tool.primary:hover { background: #58dc96; }
.steps { display: grid; grid-template-columns: repeat(5,minmax(0,1fr)); background: #161919; border-block: 1px solid var(--bench-line); }
.steps a { position: relative; padding: 8px 14px; color: var(--aw-color-text-secondary); font-size: 12px; font-weight: 600; }
.steps a + a::before { content: '›'; position: absolute; left: -3px; color: #525b57; }
.steps a:hover, .steps .current { background: #35d07f12; box-shadow: inset 0 -2px var(--aw-color-primary); color: #e7f8ef; }
.steps b { width: 20px; height: 20px; flex: none; border: 1px solid #35d07f60; border-radius: 50%; display: grid; place-items: center; font: 11px var(--bench-mono); color: var(--aw-color-primary); }
.steps .current b { background: var(--aw-color-primary); color: #0b1710; }
.console-grid { display: grid; padding: 10px 10px 8px; gap: 10px; grid-template-columns: minmax(0,1fr); }
.console-grid.inspect { grid-template-columns: minmax(0,1fr) clamp(276px, 20vw, 316px); }
.bench-inspector { height: 100%; contain: size; border: 1px solid var(--bench-line); border-radius: 8px; }
.session-info { margin: 0 10px 10px; padding: 10px 12px; border: 1px solid var(--bench-line); background: #191c1d; border-radius: 6px; gap: 12px 24px; }
.session-info a, .overview a { font-size: 12px; color: var(--aw-color-text-secondary); }
.session-info a:last-child { margin-left: auto; }
.monitor { margin: 10px; }
.chain-wrap { margin: 0 10px 10px; }
.session-info a:hover, .session-info a[aria-expanded=true], .overview a:hover, .session:hover { color: var(--aw-color-primary); }
.error { margin: 0; color: var(--aw-color-danger); overflow-wrap: anywhere; font-size: 12px; }
p.error { padding: 10px 14px 0; }
.overview { margin-top: 14px; padding: 10px 14px; border-radius: 8px; border: 1px solid var(--bench-line); background: var(--aw-color-panel); }
.overview a { flex: 1; min-width: 80px; }
.overview strong { color: var(--aw-color-text-primary); font: 600 16px var(--bench-mono); }
@media (max-width: 1150px) {
  .observations { margin-left: 0; }
  .steps a { font-size: 11px; padding-inline: 8px; }
  .console-grid.inspect { grid-template-columns: minmax(0,1fr); }
  .bench-inspector { contain: none; max-height: 440px; grid-row: 1; }
}
@media (max-width: 920px) {
  .dashboard { padding: 10px; }
  .steps a { flex-direction: column; text-align: center; gap: 4px; padding: 7px 2px; }
  .session-info a:last-child { margin-left: 0; }
}
</style>
