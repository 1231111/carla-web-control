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
        <BenchViewport ref="viewport" :sensors="sensors" :vehicle="vehicle" :map="map" :model="model">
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
.dashboard { overflow: auto; padding: 8px 12px 18px; min-height: 0; flex: 1; background: var(--aw-color-background); }
.console { background: var(--bench-surface); border: 1px solid var(--bench-edge); border-radius: 6px; overflow: hidden; }
.console-bar, .session, .summary, .observations, .actions, .tool, .steps a, .session-info, .session-info a, .overview, .overview a {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.console-bar { padding: 8px 12px; gap: 8px 14px; background: #15181a; border-bottom: 1px solid var(--bench-line); }
.session { color: inherit; min-height: 28px; max-width: 100%; }
.session strong { font-size: 13.5px; letter-spacing: .02em; }
.session strong, .summary b { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; max-width: 190px; }
.session small, .observations span { font: 11px var(--bench-mono); color: var(--bench-muted); }
.session i { height: 8px; width: 8px; margin: 0 3px 0 1px; background: var(--bench-faint); border-radius: 50%; }
.session i.online { background: var(--aw-color-primary); box-shadow: 0 0 0 3px rgb(53 208 127 / 22%); }
.summary { gap: 0; border: 1px solid var(--bench-line); border-radius: 4px; overflow: hidden; }
.summary span { display: flex; align-items: center; gap: 5px; font-size: 11px; color: var(--bench-muted);
  background: var(--bench-inset); padding: 4px 10px; }
.summary span + span { border-left: 1px solid var(--bench-line); }
.summary b { color: var(--aw-color-text-primary); max-width: 130px; font-size: 11.5px; }
.observations { margin-left: auto; gap: 12px; }
.observations span { color: var(--aw-color-text-secondary); min-width: 76px; text-align: right; }
.run { display: flex; align-items: center; gap: 4px; font-size: 11.5px; color: var(--aw-color-text-secondary);
  padding: 3px 10px; border: 1px solid var(--bench-edge); border-radius: 4px; background: transparent; }
.run.active, .tool[aria-expanded=true] { color: #8fe6b6; background: var(--bench-accent-dim); border-color: rgb(53 208 127 / 45%); }
.run.active { animation: bench-pulse 2.4s ease-in-out infinite; }
.tool { gap: 6px; height: 29px; cursor: pointer; padding: 0 11px; background: var(--bench-surface-3);
  color: var(--aw-color-text-primary); border: 1px solid var(--bench-edge); border-radius: 4px;
  font-size: 12px; font-weight: 550; transition: border-color .12s, background .12s; }
.tool:hover, .run:hover { border-color: rgb(53 208 127 / 55%); }
.tool:disabled { opacity: .6; cursor: wait; }
.tool.primary { background: var(--aw-color-primary); color: #09180e; font-weight: 700; height: 31px; padding: 0 14px; border-color: var(--aw-color-primary); }
.tool.primary:hover { background: #58dc96; }
.steps { display: grid; grid-template-columns: repeat(5,minmax(0,1fr)); background: #121516; border-bottom: 1px solid var(--bench-line); }
.steps a { position: relative; padding: 5px 14px; color: var(--aw-color-text-secondary); font-size: 12px; font-weight: 600; }
.steps a + a { border-left: 1px solid var(--bench-line); }
.steps a + a::before { content: '›'; position: absolute; left: -4px; color: var(--bench-faint); background: #121516; padding: 0 1px; }
.steps a:hover, .steps .current { background: var(--bench-accent-dim); box-shadow: inset 0 -2px var(--aw-color-primary); color: #e7f8ef; }
.steps b { width: 19px; height: 19px; flex: none; border: 1px solid rgb(53 208 127 / 40%); border-radius: 3px;
  display: grid; place-items: center; font: 11px var(--bench-mono); color: var(--aw-color-primary); }
.steps .current b { background: var(--aw-color-primary); color: #0b1710; }
.console-grid { display: grid; padding: 8px 8px 6px; gap: 8px; grid-template-columns: minmax(0,1fr); }
.console-grid.inspect { grid-template-columns: minmax(0,1fr) clamp(280px, 20vw, 320px); }
.bench-inspector { height: 100%; contain: size; border: 1px solid var(--bench-line); border-radius: 4px; background: var(--bench-surface-2); }
.session-info { margin: 0 8px 8px; padding: 8px 12px; border: 1px solid var(--bench-line);
  background: #141719; border-radius: 4px; gap: 8px 22px; }
.session-info a, .overview a { font-size: 12px; color: var(--aw-color-text-secondary); }
.session-info a:last-child { margin-left: auto; }
.monitor { margin: 8px; }
.chain-wrap { margin: 0 8px 8px; }
.session-info a:hover, .session-info a[aria-expanded=true], .overview a:hover, .session:hover { color: var(--aw-color-primary); }
.error { margin: 0; color: var(--aw-color-danger); overflow-wrap: anywhere; font-size: 12px; }
p.error { padding: 9px 14px 0; }
.overview { margin-top: 10px; padding: 9px 14px; border-radius: 4px; border: 1px solid var(--bench-line); background: var(--bench-surface-2); }
.overview a { flex: 1; min-width: 80px; }
.overview strong { color: var(--aw-color-text-primary); font: 600 16px var(--bench-mono); }
@media (max-width: 1150px) {
  .observations { margin-left: 0; }
  .steps a { font-size: 11px; padding-inline: 8px; }
  .console-grid.inspect { grid-template-columns: minmax(0,1fr); }
  .bench-inspector { contain: none; max-height: 440px; grid-row: 1; }
}
@media (max-width: 920px) {
  .dashboard { padding: 8px; }
  .steps a { flex-direction: column; text-align: center; gap: 4px; padding: 6px 2px; }
  .session-info a:last-child { margin-left: 0; }
  .summary { width: 100%; overflow-x: auto; flex-wrap: nowrap; }
}
</style>
