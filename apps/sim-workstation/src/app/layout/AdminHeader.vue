<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useAppStore } from '../stores/app'
import { useCatalogue } from '../stores/catalogue'
import { useSystemStore, userRoleLabel } from '../../modules/system/stores/system'
import { useLiveEngineStore } from '../../modules/live-engine/stores/liveEngine'
import LiveConnectionBadge from '../../modules/live-engine/components/LiveConnectionBadge.vue'
import RecordPicker from './RecordPicker.vue'
import BenchIcon from './BenchIcon.vue'
import { useTheme } from '../../shared/theme/theme'
import { logoutPlatform } from '../platformAuth'
import { useRouter } from 'vue-router'

const route = useRoute()
const router = useRouter()
const app = useAppStore()
const system = useSystemStore()
const catalogue = useCatalogue()
const live = useLiveEngineStore()
const search = ref<InstanceType<typeof RecordPicker>>()
const actions = ref<HTMLElement>()
const searchButton = ref<HTMLButtonElement>()
const avatar = ref<HTMLButtonElement>()
const panel = ref<'search' | 'account' | 'keys' | null>(null)
const soundOn = ref(false)
const logoutError = ref('')
const logoutBusy = ref(false)
const { resolved: theme, toggleTheme } = useTheme()
let audioCtx: AudioContext | undefined
function toggleSound() {
  soundOn.value = !soundOn.value
  if (!soundOn.value) return
  try {
    audioCtx ??= new AudioContext()
    const osc = audioCtx.createOscillator()
    const gain = audioCtx.createGain()
    osc.frequency.value = 880
    gain.gain.setValueAtTime(0.04, audioCtx.currentTime)
    gain.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.12)
    osc.connect(gain).connect(audioCtx.destination)
    osc.start()
    osc.stop(audioCtx.currentTime + 0.13)
  } catch { /* 音频不可用时静默，开关状态仍如实显示 */ }
}
const user = computed(() => system.actor?.name || system.actorId || '本地权限模式')
const identity = computed(() => system.actor ? userRoleLabel(system.actor.role)
  : system.actorId ? '身份信息待核验' : '使用本地默认权限')
const shortcuts = [
  ['/', '搜索任务、场景和模型'],
  ['F', '切换工作台视口全屏'],
  ['R', '打开测评报告'],
  ['?', '查看工作台快捷键'],
  ['Esc', '关闭当前面板'],
]
const home = computed(() => !route.meta.module || route.meta.module === 'dashboard')
let release: (() => void) | undefined
function close() {
  if (panel.value === 'search' && !home.value) catalogue.clear()
  panel.value = null
}
function closeOutside(event: Event) {
  if (panel.value && !actions.value?.contains(event.target as Node)) close()
}
async function openSearch() {
  panel.value = 'search'
  await nextTick()
  search.value?.focus()
}
function toggleAccount() {
  const wasOpen = panel.value === 'account' || panel.value === 'keys'
  close()
  if (!wasOpen) panel.value = 'account'
}
async function logout() {
  if (logoutBusy.value) return
  logoutBusy.value = true
  logoutError.value = ''
  try {
    await logoutPlatform()
    system.bindSessionActor(null)
    close()
    await router.replace({ name: 'login' })
  } catch (cause) {
    logoutError.value = cause instanceof Error ? cause.message : '退出登录失败，请检查平台服务。'
  } finally {
    logoutBusy.value = false
  }
}
function onShortcut(event: KeyboardEvent) {
  if (event.metaKey || event.ctrlKey || event.altKey || event.isComposing || event.repeat || event.defaultPrevented) return
  if (event.key === 'Escape' && panel.value) {
    event.preventDefault()
    event.stopPropagation()
    const opener = panel.value === 'search' ? searchButton : avatar
    close()
    opener.value?.focus()
    return
  }
  if ((event.target as HTMLElement)?.closest?.('input,textarea,select,[contenteditable],[role="dialog"]')) return
  if (event.key !== '/' && event.key !== '?') return
  event.preventDefault()
  if (event.key === '/') void openSearch()
  else {
    close()
    panel.value = 'keys'
    avatar.value?.focus()
  }
}
watch(() => route.fullPath, close)
watch(() => system.actorId, () => { close(); catalogue.clear() })
onMounted(() => {
  release = live.acquire()
  window.addEventListener('keydown', onShortcut, true)
  document.addEventListener('click', closeOutside, true)
  document.addEventListener('focusin', closeOutside)
})
onBeforeUnmount(() => {
  release?.()
  catalogue.clear()
  window.removeEventListener('keydown', onShortcut, true)
  document.removeEventListener('click', closeOutside, true)
  document.removeEventListener('focusin', closeOutside)
})
</script>

<template>
  <aside class="workspace-tools" data-testid="workspace-tools" aria-label="画布公共工具">
    <button type="button" class="toggle" :aria-label="app.sidebarCollapsed ? '展开侧栏' : '收起侧栏'"
      :title="app.sidebarCollapsed ? '展开侧栏' : '收起侧栏'" data-testid="sidebar-toggle" @click="app.toggleSidebar()">
      <BenchIcon name="toggle" />
    </button>
    <LiveConnectionBadge :status="live.status" :sensor-feed="live.sensorFeed"
      :received-at-ms="live.statusReceivedAtMs" :channel-connected="live.wsState === 'open'" />
    <div ref="actions" class="actions">
      <button ref="searchButton" type="button" class="search-toggle" aria-label="搜索任务、场景和模型" title="搜索 (/)"
        data-testid="search-toggle" :aria-expanded="panel === 'search'" aria-controls="header-search"
        @click="panel === 'search' ? close() : openSearch()"><BenchIcon name="search" /></button>
      <div v-if="panel === 'search'" id="header-search" class="lookup">
        <RecordPicker ref="search" />
      </div>
      <button type="button" class="theme-toggle" data-testid="theme-toggle" :aria-pressed="theme === 'light'"
        :aria-label="theme === 'dark' ? '切换到亮色主题' : '切换到暗色主题'"
        :title="theme === 'dark' ? '切换到亮色' : '切换到暗色'" @click="toggleTheme">{{ theme === 'dark' ? '☀ 亮色' : '☾ 暗色' }}</button>
      <button type="button" class="sound-toggle" data-testid="sound-toggle" :aria-pressed="soundOn"
        :aria-label="soundOn ? '关闭界面提示音' : '开启界面提示音'" :title="soundOn ? '提示音已开' : '提示音已关（默认）'"
        @click="toggleSound">声音{{ soundOn ? '开' : '关' }}</button>
      <button ref="avatar" type="button" class="avatar" data-testid="user-area" aria-label="账户与系统设置"
        :aria-expanded="panel === 'account' || panel === 'keys'" aria-controls="account-menu"
        :title="user + ' · 账户与系统设置'" @click="toggleAccount">{{ Array.from(user)[0] }}</button>
      <nav class="account" v-if="panel === 'account' || panel === 'keys'" id="account-menu" aria-label="账户与系统设置">
        <div class="identity"><strong>{{ user }}</strong><small>{{ identity }}</small></div>
        <p v-if="logoutError" class="logout-error" role="alert">{{ logoutError }}</p>
        <button type="button" data-testid="platform-logout" :disabled="logoutBusy" @click="logout">
          {{ logoutBusy ? '正在退出…' : '退出平台登录' }}
        </button>
        <p class="account-note">权限、审计与资源监控由左侧平台治理中心进入。</p>
        <button type="button" :aria-expanded="panel === 'keys'" aria-controls="header-shortcuts"
          data-testid="header-shortcuts-toggle" @click="panel = panel === 'keys' ? 'account' : 'keys'">
          <BenchIcon name="keyboard" />键盘快捷键<kbd>?</kbd>
        </button>
        <section v-if="panel === 'keys'" id="header-shortcuts" aria-label="工作台快捷键">
          <div v-for="[key, label] in shortcuts" :key="key">{{ label }}<kbd>{{ key }}</kbd></div>
          <small>F 和 R 仅在仿真工作台生效。输入文字时快捷键暂停，Esc 仍可关闭搜索。</small>
        </section>
      </nav>
    </div>
  </aside>
</template>

<style scoped>
/* 公共工具落在功能轨底部，不占用工作站和业务页的纵向画布。 */
.workspace-tools { display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
  position: absolute; left: 28px; bottom: 12px; z-index: 65; width: calc(var(--sidebar-w) - 28px);
  padding: 10px 4px; border-radius: 14px; background: var(--glass-bg-strong);
  backdrop-filter: var(--glass-blur); box-shadow: var(--glass-highlight), var(--glass-shadow); }
.workspace-tools > :deep(.live-connection) { order: 3; width: 100%; padding-left: 3px; }
h1 { margin: 0; font-size: 15px; line-height: 1.3; letter-spacing: .03em; }
p { margin: 1px 0 0; color: var(--bench-muted); font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.actions { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; position: relative; }
button, .account a { display: flex; align-items: center; gap: 9px; background: transparent; border-radius: 4px;
  height: 32px; padding: 0 10px; cursor: pointer; font-size: 12.5px; color: var(--aw-color-text-secondary);
  transition: background .12s, color .12s; }
.toggle { padding: 0 2px; }
.toggle:hover, .search-toggle:is(:hover,[aria-expanded=true]) { color: var(--aw-color-primary); }
.theme-toggle { font-size: 11.5px; height: 28px; padding: 0 6px; border-radius: 8px; background: var(--glass-bg-soft); }
.theme-toggle:hover { color: var(--aw-color-primary); }
.sound-toggle { background: transparent; font: 11px var(--bench-mono); letter-spacing: .05em; height: 28px; padding: 0 2px; }
.sound-toggle[aria-pressed=true] { color: var(--aw-color-primary); }
.avatar { justify-content: center; width: 32px; padding: 0; color: #0d1511; background: #cfe3d6;
  border-radius: 10px; font-weight: 700; }
.avatar:is(:hover,[aria-expanded=true]) { background: var(--aw-color-primary); }
.account, .lookup { position: absolute; left: 0; bottom: calc(100% + 18px); width: min(280px, 80vw); }
.lookup { width: min(330px, 72vw); border-radius: 16px; background: var(--glass-bg-strong);
  -webkit-backdrop-filter: var(--glass-blur); backdrop-filter: var(--glass-blur);
  box-shadow: var(--glass-highlight), 0 24px 56px rgb(0 0 0 / 62%); }
.lookup :deep(input) { min-width: 0; flex: 1; }
.account { background: var(--glass-bg-strong); border-radius: 16px; padding: 6px;
  -webkit-backdrop-filter: var(--glass-blur); backdrop-filter: var(--glass-blur);
  box-shadow: var(--glass-highlight), 0 24px 56px rgb(0 0 0 / 62%); max-height: calc(100dvh - 64px); overflow: auto; }
.identity { padding: 8px 10px 10px; margin-bottom: 6px; overflow-wrap: anywhere; }
.account-note { margin: 0; padding: 4px 10px 8px; font-size: 11.5px; color: var(--bench-muted); }
small { display: block; font-size: 11.5px; color: var(--bench-muted); margin-top: 3px; }
.account button { width: 100%; }
.logout-error { color:#fca5a5; white-space:normal; }
.account :is(a,button):hover, .account button[aria-expanded=true] { background: var(--bench-surface-3); color: var(--aw-color-text-primary); }
section { margin-top: 6px; padding: 8px 10px; }
section div { display: flex; align-items: center; font-size: 12px; line-height: 28px; }
kbd { margin-left: auto; min-width: 22px; text-align: center; padding: 1px 4px; font: 11px/16px var(--bench-mono);
  color: var(--aw-color-text-secondary); border-radius: 3px; background: var(--bench-inset); }
:deep(.live-connection) { border: 0; background: transparent; font-size: 11.5px; padding: 2px 0; font-variant-numeric: tabular-nums; }
:deep(.live-connection.online) { color: var(--aw-color-primary); }
.sidebar-collapsed .workspace-tools { width: 42px; left: 24px; justify-content: center; }
.sidebar-collapsed .theme-toggle, .sidebar-collapsed .sound-toggle,
.sidebar-collapsed .workspace-tools > :deep(.live-connection) { display: none; }
@media (max-width: 980px) {
  .workspace-tools { width: 42px; left: 24px; justify-content: center; }
  .theme-toggle, .sound-toggle, .workspace-tools > :deep(.live-connection) { display: none; }
}
@media (max-width: 560px) { .theme-toggle { font-size: 11.5px; height: 28px; padding: 0 6px; border-radius: 8px; background: var(--glass-bg-soft); }
.theme-toggle:hover { color: var(--aw-color-primary); }
.sound-toggle { display: none; } }
</style>
