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
const brakeOpen = ref(false)
const overviewOpen = ref(false)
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
  brakeOpen.value = true
}
const connLabel = computed(() => !live.status ? '连接中' : live.status?.connected ? '已连接' : '未连接')
const error = computed(() => {
  if (/Failed to fetch|NetworkError|Load failed/i.test(live.lastError)) return '暂时无法读取引擎状态，请检查仿真服务。'
  if (live.lastError) return live.lastError
  if (live.status && live.wsState && live.wsState !== 'open') return '实时通道暂不可用，显示最近一次观测'
  return ''
})
const run = computed(() => app.runState && app.runState !== 'idle' ? runStateLabels[app.runState] : '')
const task = computed(() => catalogue.tasks.items?.find(item => app.run && item.runIds?.some(id => id === app.run?.id || id === app.run?.runId)))
const map = computed(() => { const raw = String(live.status?.connected && live.status.current_map || '').split('/').pop() || ''; return !raw ? '地图待核验' : /town/i.test(raw) ? '城镇道路场景' : '仿真道路场景' })
const vehicle = computed(() => {
  const type = live.status?.connected && live.status.ego?.type
  if (!type) return live.connected && live.status?.ego === null ? '尚未创建自车' : '车型待核验'
  return type === 'vehicle.tesla.model3' ? '纯电轿车' : type === 'vehicle.nissan.patrol' ? '越野型多用途车' : '仿真车辆'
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
    if (brakeOpen.value && !trialBusy.value) brakeOpen.value = false
    else if (inspector.value) inspector.value = false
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
              <div class="hud-status">
                <span class="conn" :title="live.status?.connected ? '仿真引擎已连接' : '仿真引擎未连接，启动引擎后点重新连接'">
                  <i :class="{ online: live.status?.connected && live.wsState === 'open' }" />{{ connLabel }}
                </span>
                <button v-if="!live.status?.connected" type="button" class="tool" data-testid="hud-reconnect" title="重新读取引擎状态" @click="live.refresh()"><BenchIcon name="refresh" /></button>
                <RouterLink v-if="task" class="session" :to="{ path: '/tasks', query: { select: task.id } }" :title="task.name"><strong>{{ task.name }}</strong></RouterLink>
                <RouterLink v-if="run" class="run" :class="{ active: app.runState === 'RUNNING' }" :to="monitoring ? '/' : '/?panel=monitor'">{{ run }}</RouterLink>
                <span v-if="live.status?.connected && live.status?.ego?.id" data-testid="bench-ego-readback">{{ vehicle }} · 自车 #{{ live.status.ego.id }}</span>
                <span v-else-if="live.status?.connected && live.status?.ego === null">未创建自车</span>
                <span v-if="app.runState === 'RUNNING' && live.status?.frame_id != null">帧 #{{ live.status.frame_id }}</span>
              </div>
              <div class="hud-actions" role="group" aria-label="视口工具">
                <button class="tool icon" :aria-expanded="inspector" aria-label="检查器" title="检查器：只读观察会话与参与者" @click="inspector = !inspector"><BenchIcon name="toggle" /></button>
                <button class="tool icon" :aria-expanded="sensors" data-testid="toggle-sensors" aria-label="传感器小窗" title="传感器小窗：激光雷达/雷达/GNSS/IMU" @click="sensors = !sensors"><BenchIcon name="activity" /></button>
                <button v-if="single" type="button" class="tool icon primary" data-testid="open-brake-trial" aria-label="单车制动测试" title="单车制动测试：60 km/h 紧急制动工况" @click="showTrial"><BenchIcon name="bolt" /></button>
                <button class="tool icon" aria-label="全屏视口" title="全屏视口 (F)" @click="viewport?.fullscreen()"><BenchIcon name="fullscreen" /></button>
              </div>
            </div>
          </template>
          <div v-show="single && !controlling" ref="spawnTarget" class="spawn-target" />
          <BenchDeck :inert="trialBusy || takeoverActive || operationBlocked" :vehicle="vehicle" :map="map" :model="model" @mode-change="mode = $event" />
        </BenchViewport>
        <BenchInspector v-if="inspector" @collapse="inspector = false" />
      </div>
      <Teleport to="body">
        <div v-if="single && brakeOpen" id="brake-trial" class="brake-overlay" data-testid="brake-dialog"
          @click.self="!trialBusy && (brakeOpen = false)">
          <section class="brake-dialog" role="dialog" aria-modal="true" aria-label="单车制动测试">
            <header>
              <strong>单车制动测试</strong><span>60 km/h 紧急制动工况</span>
              <button type="button" class="brake-close" :disabled="trialBusy" aria-label="关闭制动测试"
                :title="trialBusy ? '工况运行中，完成后可关闭' : '关闭（Esc）'" @click="brakeOpen = false">×</button>
            </header>
            <BrakeTrial :locked="takeoverActive || operationBlocked" @busy="trialBusy = $event" />
          </section>
        </div>
      </Teleport>
      <div class="bottom-bar">
      <BenchStatusPanel :mode="mode" :vehicle="vehicle" />
      <div class="bottom-tools">
      <div class="chain-wrap"><ParticipantChain :mode="mode" /></div>
      <nav class="session-info" aria-label="仿真工具">
        <RouterLink :to="monitoring ? '/' : '/?panel=monitor'" :aria-expanded="monitoring"><BenchIcon name="activity" />{{ monitoring ? '收起监控' : '运行监控' }}</RouterLink>
        <RouterLink v-if="single" :to="controlling ? '/' : '/?panel=control'" :aria-expanded="controlling"><BenchIcon name="refresh" />{{ controlling ? '收起运行控制' : '运行控制' }}</RouterLink>
        <RouterLink to="/scenario-editor"><BenchIcon name="scene" />场景编辑</RouterLink>
        <RouterLink :to="replayLink"><BenchIcon name="monitor" />回放分析</RouterLink>
        <RouterLink :to="reportLink"><BenchIcon name="data" />报告与证据</RouterLink>
        <button type="button" class="tool-link" data-testid="open-overview" aria-haspopup="dialog" @click="overviewOpen = true"><BenchIcon name="data" />业务概览</button>
      </nav>
      </div>
      </div>
      <div ref="monitor" class="runtime-panels">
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
    <Teleport to="body">
    <div v-if="overviewOpen" class="brake-overlay" data-testid="overview-dialog" @click.self="overviewOpen = false">
    <section class="brake-dialog overview-dialog" role="dialog" aria-modal="true" aria-label="业务记录概览">
      <header><strong>业务记录概览</strong><span>点击条目进入对应页面</span>
        <button type="button" class="brake-close" aria-label="关闭概览" @click="overviewOpen = false">×</button></header>
      <div class="overview">
      <RouterLink v-for="key in counts" :key="key" :to="sectionDestination(key, undefined)" :data-testid="'overview-' + key">
        {{ recordLabels[key] }} <strong>{{ catalogue[key].items?.length ?? '—' }}</strong>
        <small v-if="catalogue[key].error" class="error">读取失败 · {{ catalogue[key].error }}</small>
        <small v-else-if="catalogue[key].loading">读取中…</small>
      </RouterLink>
      <button class="tool" data-testid="dashboard-refresh" :disabled="catalogue.loading" @click="catalogue.refresh()"><BenchIcon name="refresh" />刷新概览</button>
      </div>
    </section>
    </div>
    </Teleport>
  </div>
</template>

<style scoped>
/* 一体化画布：无横条、无卡片块，区域靠间距与字号层级区分 */
.dashboard { overflow: auto; padding: 2px 18px 16px 2px; min-height: 0; flex: 1; background: transparent; }
.console { display: grid; grid-template-rows: auto minmax(400px, 1fr) auto auto; min-height: 100%;
  min-width: 0; background: transparent; }
.hud-session { display: flex; align-items: center; gap: 18px; flex-wrap: wrap; text-shadow: 0 1px 10px rgb(0 0 0 / 85%), 0 0 24px rgb(0 0 0 / 55%); }
.session, .hud-status, .hud-actions, .session-info, .session-info a, .overview, .overview a {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.session { color: inherit; max-width: 100%; }
.session strong { font-size: 14px; letter-spacing: .02em; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; max-width: 260px; }
.session small, .hud-status { font: 11px var(--bench-mono); color: #b9c4bc; }
.conn { display: inline-flex; align-items: center; gap: 6px; }
.conn i, .session i { height: 8px; width: 8px; flex: none; background: var(--bench-faint); border-radius: 50%; }
.conn i.online, .session i.online { background: var(--aw-color-primary); box-shadow: 0 0 10px rgb(53 208 127 / 80%); }
.hud-status { gap: 14px; }
.run { color: #cfe0d4; font-size: 11.5px; }
.run.active { color: var(--aw-color-primary); font-weight: 700; animation: bench-pulse 2.4s ease-in-out infinite; }
.hud-actions { gap: 6px; margin-left: auto; }
.tool.icon { padding: 5px; border-radius: 6px; background: rgb(10 16 13 / 45%); backdrop-filter: blur(6px); }
.tool { display: inline-flex; align-items: center; gap: 5px; padding: 2px 0; cursor: pointer; background: transparent;
  color: #cfe0d4; font-size: 12px; font-weight: 550; text-shadow: inherit; }
.tool:hover, .run:hover, .session:hover { color: var(--aw-color-primary); }
.tool[aria-expanded=true], .tool[aria-pressed=true], .tool.primary { color: var(--aw-color-primary); font-weight: 700; }
.monitor nav { margin-bottom: 12px; }
.spawn-target { position: absolute; left: 16px; bottom: calc(var(--bench-toolbar-space, 96px) + 6px);
  z-index: 6; max-width: calc(100% - 32px); max-height: calc(100% - var(--bench-toolbar-space, 96px) - 120px); overflow: auto; }
.spawn-target:empty { display: none; }
.tool:disabled { opacity: .6; cursor: wait; }
.console-grid { display: grid; grid-row: 2; gap: 18px; grid-template-columns: minmax(0,1fr); min-width: 0; min-height: 0; }
.console-grid.inspect { grid-template-columns: minmax(0,1fr) clamp(280px, 20vw, 320px); }
.bench-inspector { height: 100%; contain: size; background: transparent; }
/* 底部遥测条：与视口同属一块毛玻璃画布，指标行 + 工具行靠间距分层 */
.bottom-bar { display: grid; grid-row: 3; gap: 0; min-width: 0; margin-top: 8px;
  padding: 4px 18px 10px; border-radius: 20px;
  background: linear-gradient(180deg,
    color-mix(in srgb, var(--glass-bg) 88%, var(--aw-color-primary) 4%),
    color-mix(in srgb, var(--glass-bg) 96%, transparent));
  backdrop-filter: var(--glass-blur);
  box-shadow: var(--glass-highlight), var(--glass-shadow); }
.bottom-tools { display: flex; align-items: center; gap: 8px 18px; flex-wrap: wrap; min-width: 0;
  padding: 7px 6px 0; border-top: 1px solid color-mix(in srgb, var(--bench-muted) 14%, transparent); }
.bottom-bar :deep(.status-panel), .bottom-bar .chain-wrap { margin: 0; }
.bottom-bar :deep(.summary) { padding: 4px 0; }
.bottom-bar :deep(.summary span) { display: none; }
.session-info { margin: 0 0 0 auto; min-width: 0; gap: 6px 14px; flex-wrap: wrap; }
.bottom-bar :deep(.summary) { flex-wrap: wrap; }
.bottom-bar :deep(.summary b) { margin-left: 0; }
.session-info a, .session-info .tool-link { flex-wrap: nowrap; white-space: nowrap; }
.session-info a, .overview a { font-size: 12.5px; color: var(--aw-color-text-secondary); }
.session-info a:last-child { margin-left: auto; }
.runtime-panels { grid-row: 4; min-width: 0; }
.monitor { margin: 14px 0 0; }
.chain-wrap { margin: 0; min-width: 0; }
.session-info a:hover, .session-info a[aria-expanded=true], .overview a:hover { color: var(--aw-color-primary); }
.error { margin: 0; color: var(--aw-color-danger); overflow-wrap: anywhere; font-size: 12px; }
p.error { grid-row: 1; padding: 0 0 8px; }
.overview { margin-top: 6px; gap: 14px 34px; }
.overview-dialog { width: min(720px, 100%); }
.tool-link { display: inline-flex; align-items: center; gap: 8px; border: 0; background: transparent; cursor: pointer;
  font-size: 12.5px; color: var(--aw-color-text-secondary); padding: 0; }
.tool-link:hover { color: var(--aw-color-primary); }
.overview strong { color: var(--aw-color-text-primary); font: 600 15px var(--bench-mono); margin-left: 2px; }
.brake-overlay { position: fixed; inset: 0; z-index: 60; display: grid; place-items: center;
  padding: 28px; background: rgb(6 10 9 / 55%); backdrop-filter: blur(10px) saturate(1.3); }
.brake-dialog { width: min(880px, 100%); max-height: calc(100dvh - 56px); overflow: auto;
  padding: 20px 26px 24px; border-radius: 22px; color: var(--aw-color-text-primary);
  background: var(--glass-bg-strong); backdrop-filter: var(--glass-blur);
  box-shadow: var(--glass-highlight), 0 32px 80px rgb(0 0 0 / 60%); }
.brake-dialog header { display: flex; align-items: baseline; gap: 12px; margin-bottom: 6px; }
.brake-dialog header strong { font-size: 16px; letter-spacing: .04em; }
.brake-dialog header span { font-size: 12px; color: var(--bench-muted); }
.brake-close { margin-left: auto; border: 0; background: transparent; cursor: pointer;
  color: var(--aw-color-text-secondary); font-size: 20px; line-height: 1; padding: 2px 6px; }
.brake-close:hover:not(:disabled) { color: var(--aw-color-primary); }
.brake-close:disabled { opacity: .35; cursor: not-allowed; }
@media (max-width: 1150px) {
  .console-grid.inspect { grid-template-columns: minmax(0,1fr); }
  .bench-inspector { contain: none; max-height: 440px; grid-row: 1; }
}
@media (max-width: 920px) {
  .dashboard { padding: 4px 10px 18px; }
  .session-info a:last-child { margin-left: 0; }
  .session-info { margin-left: 0; width: 100%; }
  .bottom-bar { padding-inline: 12px; }
}
</style>
