<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAppStore } from '../../../app/stores/app'
import { recordLabels, searchKeys, useCatalogue } from '../../../app/stores/catalogue'
import BenchIcon from '../../../app/layout/BenchIcon.vue'
import { runStateLabels } from '../../closed-loop/models/runtime'
import { useLiveEngineStore } from '../../live-engine/stores/liveEngine'
import LiveCarlaControls from '../../live-engine/components/LiveCarlaControls.vue'
import CarlaReplayViewer from '../../live-engine/components/CarlaReplayViewer.vue'
import { controlSections, type ControlSection } from '../../live-engine/models/controlSections'
import BenchViewport from './BenchViewport.vue'
import BenchInspector from './BenchInspector.vue'
import BenchDeck from './BenchDeck.vue'
import BenchMonitor from './BenchMonitor.vue'
import ParticipantChain from './ParticipantChain.vue'
import BenchStatusPanel from './BenchStatusPanel.vue'
import BrakeTrial from './BrakeTrial.vue'
import { sectionDestination } from '../../../app/layout/nav'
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
const controlling = computed(() => route.query.panel === 'control')
const replayId = computed(() => route.query.panel === 'replay' && typeof route.query.runId === 'string' ? route.query.runId.trim() : '')
const replayLink = computed(() => app.run?.runId ? { path: '/', query: { panel: 'replay', runId: app.run.runId } } : '/scenario-editor?panel=replay')
const reportLink = computed(() => sectionDestination('reports', undefined, replayId.value || app.run?.runId))
const section = ref<ControlSection>('driving')
const spawnTarget = ref<HTMLElement>()
const trial = ref<HTMLElement>()
const takeoverActive = ref(false), takeoverBlocked = ref(false), operationBlocked = ref(false), trialBusy = ref(false)
const activeRun = computed(() => !!app.runState && ['INITIALIZING', 'READY', 'RUNNING', 'PAUSED', 'STOPPING'].includes(app.runState))
const mode = ref<ExecutionMode>(route.query.mode === 'multi-vut' ? 'multi-vut' : 'single-ai')
const single = computed(() => mode.value === 'single-ai')
const manualLocked = computed(() => takeoverBlocked.value || trialBusy.value || !app.runState || activeRun.value
  || !controlsMounted.value || live.wsState !== 'open')
const controlsMounted = ref(false)
watch([single, () => live.connected, controlling], ([enabled, connected, visible]) => {
  if (enabled && (connected || visible)) controlsMounted.value = true
}, { immediate: true })
async function showTrial() {
  if (document.fullscreenElement) await document.exitFullscreen()
  const details = trial.value?.querySelector('details')
  if (details) details.open = true
  await nextTick()
  trial.value?.scrollIntoView?.({ block: 'start' })
}
const source = computed(() => !live.status ? '等待真实会话状态' : live.status.connected ? '真实引擎会话' : '真实引擎未连接')
const error = computed(() => {
  if (/Failed to fetch|NetworkError|Load failed/i.test(live.lastError)) return '暂时无法读取引擎状态，请检查仿真服务。'
  if (live.lastError) return live.lastError
  if (live.status && live.wsState && live.wsState !== 'open') return '实时通道暂不可用，显示最近一次观测'
  return ''
})
const run = computed(() => app.runState === 'idle' ? '无活动 Run' : app.runState ? runStateLabels[app.runState] : '运行状态待核验')
const task = computed(() => catalogue.tasks.items?.find(item => app.run && item.runIds?.some(id => id === app.run?.id || id === app.run?.runId)))
const map = computed(() => { const raw = String(live.status?.connected && live.status.current_map || '').split('/').pop() || ''; return !raw ? '地图待核验' : /town/i.test(raw) ? '城镇道路场景' : '仿真道路场景' })
const vehicle = computed(() => {
  const type = live.status?.connected && live.status.ego?.type
  if (!type) return live.connected && live.status?.ego === null ? '尚未创建自车' : '车型待核验'
  return type === 'vehicle.tesla.model3' ? 'Model 3' : type === 'vehicle.nissan.patrol' ? 'Patrol' : '仿真车辆'
})
const model = computed(() => {
  if (!app.run) return '暂无运行绑定'
  const { algorithmVersionId: id, algorithmVersion: version } = app.run
  if (!id) return '未绑定'
  // Only name a registered version if it matches the immutable Run snapshot.
  const match = catalogue.algorithms.items?.find(row => row.id === id && row.detail === 'v' + version)
  return match ? (/pid/i.test(match.name) ? '比例积分微分基准算法' : /[\u4e00-\u9fff]/.test(match.name) ? match.name.replace(/CARLA/g, '仿真引擎') : '已选算法') + ' · ' + String(match.detail).replace(/^v/, '第 ') + ' 版' : '已绑定算法版本'
})
const counts = ['projects', ...searchKeys] as const
function onShortcut(event: KeyboardEvent) {
  if (event.altKey || event.ctrlKey || event.metaKey || event.isComposing || event.repeat || event.defaultPrevented) return
  if ((event.target as HTMLElement)?.closest?.('input,textarea,select,[contenteditable],[role="dialog"]')) return
  if (event.key.toLowerCase() === 'f') void viewport.value?.fullscreen()
  else if (event.key.toLowerCase() === 'r') void router.push(reportLink.value)
  else if (event.key === 'Escape' && !document.fullscreenElement) {
    if (inspector.value) inspector.value = false
    else if (monitoring.value || controlling.value || replayId.value) void router.push('/')
    else sensors.value = false
  }
}
async function showMonitor(open: boolean) {
  await nextTick()
  if (open) monitor.value?.scrollIntoView?.({ block: 'start' })
  else dashboard.value?.scrollTo?.({ top: 0 })
}
watch(controlling, open => { if (open) section.value = 'driving' })
watch([monitoring, controlling, replayId], ([monitorOpen, controlOpen, replay]) => showMonitor(monitorOpen || controlOpen || !!replay))
watch(() => route.hash, value => { if (value === '#brake-trial') void showTrial() })
onMounted(() => {
  catalogue.refresh()
  if (route.hash === '#brake-trial') void showTrial()
  else if (monitoring.value || controlling.value || replayId.value) void showMonitor(true)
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
      <p v-if="error" class="error" role="status">{{ error }}</p>
      <div class="console-grid" :class="{ inspect: inspector }">
        <BenchViewport ref="viewport" :sensors="sensors" @close-sensors="sensors = false"
          :single="single" :locked="manualLocked" @active="takeoverActive = $event">
          <template #hud>
            <div class="hud-session">
              <RouterLink class="session" :to="task ? { path: '/tasks', query: { select: task.id } } : '/tasks'">
                <i :class="{ online: live.connected && live.wsState === 'open' }" />
                <strong>{{ task?.name || (app.run ? '平台运行记录' : '当前仿真会话') }}</strong>
                <small>{{ app.run?.engine || source }}</small>
              </RouterLink>
              <div class="hud-status">
                <RouterLink class="run" :class="{ active: app.runState === 'RUNNING' }" :to="monitoring ? '/' : '/?panel=monitor'">{{ run }}</RouterLink>
                <span>{{ live.connected ? '引擎已连接' : '引擎未连接' }}</span>
                <span v-if="live.connected && live.status?.ego?.id" data-testid="bench-ego-readback">{{ vehicle }} · 自车 #{{ live.status.ego.id }}</span>
                <span v-else-if="live.connected && live.status?.ego === null">未创建自车</span>
                <span>帧 #{{ live.status?.connected ? live.status.frame_id ?? '—' : '—' }}</span>
              </div>
              <div class="hud-actions">
                <button class="tool" :aria-expanded="inspector" @click="inspector = !inspector">检查器</button>
                <button class="tool" :aria-expanded="sensors" data-testid="toggle-sensors" @click="sensors = !sensors">传感器小窗</button>
                <button v-if="single" type="button" class="tool primary" data-testid="open-brake-trial" @click="showTrial">单车制动测试 ↓</button>
                <button class="tool" aria-label="全屏视口" title="全屏视口 (F)" @click="viewport?.fullscreen()"><BenchIcon name="fullscreen" />全屏</button>
              </div>
            </div>
          </template>
          <div v-show="single && !controlling" ref="spawnTarget" class="spawn-target" />
          <BenchDeck :inert="trialBusy || takeoverActive || operationBlocked" :vehicle="vehicle" :map="map" :model="model" @mode-change="mode = $event" />
        </BenchViewport>
        <BenchInspector v-if="inspector" @collapse="inspector = false" />
      </div>
      <div v-if="single" id="brake-trial" ref="trial">
        <BrakeTrial :locked="takeoverActive || operationBlocked" @busy="trialBusy = $event" />
      </div>
      <BenchStatusPanel :mode="mode" :vehicle="vehicle" />
      <div class="chain-wrap"><ParticipantChain :mode="mode" /></div>
      <nav class="session-info" aria-label="仿真工具">
        <RouterLink :to="monitoring ? '/' : '/?panel=monitor'" :aria-expanded="monitoring"><BenchIcon name="activity" />{{ monitoring ? '收起监控' : '运行监控' }}</RouterLink>
        <RouterLink v-if="single" :to="controlling ? '/' : '/?panel=control'" :aria-expanded="controlling"><BenchIcon name="refresh" />{{ controlling ? '收起运行控制' : '运行控制' }}</RouterLink>
        <RouterLink to="/scenario-editor"><BenchIcon name="scene" />场景编辑</RouterLink>
        <RouterLink :to="replayLink"><BenchIcon name="monitor" />回放分析</RouterLink>
        <RouterLink :to="reportLink"><BenchIcon name="data" />报告与证据</RouterLink>
        <RouterLink to="/resources">资源监控 ↗</RouterLink>
      </nav>
      <div ref="monitor">
        <div v-if="monitoring" class="monitor"><BenchMonitor /></div>
        <CarlaReplayViewer v-if="replayId" :key="replayId" :run-id="replayId" @close="router.push('/')" />
        <div v-if="controlsMounted" v-show="single && controlling" class="monitor">
          <nav class="hud-actions" aria-label="运行控制">
            <button v-for="tab in controlSections" :key="tab.id" class="tool" type="button" :aria-pressed="section === tab.id"
              @click="section = tab.id">{{ tab.label }}</button>
          </nav>
          <LiveCarlaControls :section="section" :visible="single && controlling" :takeover-active="takeoverActive || trialBusy"
            :spawn-target="controlling ? null : spawnTarget" :spawn-locked="activeRun || !app.runState || !single"
            @takeover-blocked="takeoverBlocked = $event" @operation-blocked="operationBlocked = $event" />
        </div>
      </div>
    </div>
    <section class="overview" aria-label="业务记录概览">
      <RouterLink v-for="key in counts" :key="key" :to="sectionDestination(key, undefined)" :data-testid="'overview-' + key">
        {{ recordLabels[key] }} <strong>{{ catalogue[key].items?.length ?? '—' }}</strong>
        <small v-if="catalogue[key].error" class="error">读取失败 · {{ catalogue[key].error }}</small>
        <small v-else-if="catalogue[key].loading">读取中…</small>
      </RouterLink>
      <button class="tool" data-testid="dashboard-refresh" :disabled="catalogue.loading" @click="catalogue.refresh()"><BenchIcon name="refresh" />刷新概览</button>
    </section>
  </div>
</template>

<style scoped>
/* 一体化画布：无横条、无卡片块，区域靠间距与字号层级区分 */
.dashboard { overflow: auto; padding: 2px 18px 16px 2px; min-height: 0; flex: 1; background: transparent; }
.console { background: transparent; }
.hud-session { display: grid; gap: 5px; text-shadow: 0 1px 10px rgb(0 0 0 / 85%), 0 0 24px rgb(0 0 0 / 55%); }
.session, .hud-status, .hud-actions, .session-info, .session-info a, .overview, .overview a {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.session { color: inherit; max-width: 100%; }
.session strong { font-size: 14px; letter-spacing: .02em; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; max-width: 260px; }
.session small, .hud-status { font: 11px var(--bench-mono); color: #b9c4bc; }
.session i { height: 8px; width: 8px; flex: none; background: var(--bench-faint); border-radius: 50%; }
.session i.online { background: var(--aw-color-primary); box-shadow: 0 0 10px rgb(53 208 127 / 80%); }
.hud-status { gap: 14px; }
.run { color: #cfe0d4; font-size: 11.5px; }
.run.active { color: var(--aw-color-primary); font-weight: 700; animation: bench-pulse 2.4s ease-in-out infinite; }
.hud-actions { gap: 16px; }
.tool { display: inline-flex; align-items: center; gap: 5px; padding: 2px 0; cursor: pointer; background: transparent;
  color: #cfe0d4; font-size: 12px; font-weight: 550; text-shadow: inherit; }
.tool:hover, .run:hover, .session:hover { color: var(--aw-color-primary); }
.tool[aria-expanded=true], .tool[aria-pressed=true], .tool.primary { color: var(--aw-color-primary); font-weight: 700; }
.monitor nav { margin-bottom: 12px; }
.spawn-target { position: absolute; left: 16px; bottom: 80px; z-index: 6; max-width: calc(100% - 32px); max-height: calc(100% - 200px); overflow: auto; }
.spawn-target:empty { display: none; }
.tool:disabled { opacity: .6; cursor: wait; }
.console-grid { display: grid; gap: 18px; grid-template-columns: minmax(0,1fr); }
.console-grid.inspect { grid-template-columns: minmax(0,1fr) clamp(280px, 20vw, 320px); }
.bench-inspector { height: 100%; contain: size; background: transparent; }
.session-info { margin: 12px 0 0; gap: 8px 24px; }
.session-info a, .overview a { font-size: 12.5px; color: var(--aw-color-text-secondary); }
.session-info a:last-child { margin-left: auto; }
.monitor { margin: 14px 0 0; }
.chain-wrap { margin: 10px 0 0; }
.session-info a:hover, .session-info a[aria-expanded=true], .overview a:hover { color: var(--aw-color-primary); }
.error { margin: 0; color: var(--aw-color-danger); overflow-wrap: anywhere; font-size: 12px; }
p.error { padding: 0 0 8px; }
.overview { margin-top: 14px; gap: 10px 30px; }
.overview strong { color: var(--aw-color-text-primary); font: 600 15px var(--bench-mono); margin-left: 2px; }
@media (max-width: 1150px) {
  .console-grid.inspect { grid-template-columns: minmax(0,1fr); }
  .bench-inspector { contain: none; max-height: 440px; grid-row: 1; }
}
@media (max-width: 920px) {
  .dashboard { padding: 4px 10px 18px; }
  .session-info a:last-child { margin-left: 0; }
}
</style>
