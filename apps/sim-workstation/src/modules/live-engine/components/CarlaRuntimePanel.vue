<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { AwButton, AwPanel } from '../../../shared/components'
import type { LiveObject } from '../models/merge'
import { CarlaRuntimeNotSubmitted, carlaRuntimeApi, parseCarlaRuntime, type CarlaRuntimeStatus } from '../services/carlaRuntime'
import { liveSourceKey } from '../services/liveEngine'

const props = withDefaults(defineProps<{ status: LiveObject | null; locked?: boolean }>(), { locked: false })
const emit = defineEmits<{ (event: 'changed'): void }>()
const runtime = shallowRef<CarlaRuntimeStatus | null>(null)
const busy = ref(false), error = ref(''), message = ref(''), uncertain = ref(false), pendingId = ref<string | null>(null)
let disposed = false, generation = 0, controller: AbortController | null = null, writing = false
let lastWrite: 'start' | 'connect' | null = null
const connected = computed(() => props.status?.connected === true)
const sourceKey = computed(() => props.status ? `${props.status.connected}:${liveSourceKey(props.status)}` : '')
const operation = computed(() => props.status?.operation)
const queued = computed(() => !!pendingId.value || ['queued', 'running'].includes(operation.value?.status))
const blocked = computed(() => props.locked || busy.value || uncertain.value || queued.value || connected.value || !props.status)
const canStart = computed(() => !blocked.value && runtime.value?.running === false)
const canConnect = computed(() => !blocked.value && runtime.value?.rpc_port_open === true)
watch([() => operation.value?.id, () => operation.value?.status, connected], () => {
  if (connected.value || pendingId.value && operation.value?.id === pendingId.value && ['succeeded', 'failed', 'cancelled'].includes(operation.value?.status)) pendingId.value = null
})
watch(sourceKey, (next, previous) => {
  if (!previous || next === previous) return
  generation++; controller?.abort(); controller = null; busy.value = false
  runtime.value = null; message.value = ''
  if (writing) uncertain.value = true
  writing = false
  error.value = '真实来源已变化，请刷新运行状态；未重发启动或连接操作。'
}, { flush: 'sync' })
async function refresh() {
  if (disposed || busy.value) return
  const version = generation, owned = new AbortController()
  controller = owned; busy.value = true; error.value = ''
  try {
    const value = await carlaRuntimeApi.getStatus(owned.signal)
    if (disposed || owned.signal.aborted || version !== generation) return
    runtime.value = value
    if (connected.value || lastWrite === 'start' && value.running && value.rpc_port_open) uncertain.value = false
  } catch (cause) {
    if (!disposed && !owned.signal.aborted && version === generation) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (controller === owned) { controller = null; if (!disposed) busy.value = false }
  }
}
async function execute(action: 'start' | 'connect') {
  if (action === 'start' ? !canStart.value : !canConnect.value) return
  const version = generation, owned = new AbortController(), expected = props.status
  lastWrite = action
  controller = owned; busy.value = true; writing = true; error.value = ''; message.value = ''
  try {
    const result = await carlaRuntimeApi[action](expected, owned.signal)
    if (disposed || owned.signal.aborted || version !== generation) return
    if (result.runtime) runtime.value = parseCarlaRuntime(result.runtime)
    if (result.accepted === true && typeof result.operation?.id === 'string') pendingId.value = result.operation.id
    message.value = action === 'start' ? '已提交CARLA启动请求，请刷新核对RPC状态。' : '已提交连接请求，请以真实会话状态确认；不会自动再次连接。'
    emit('changed')
  } catch (cause) {
    if (!disposed && !owned.signal.aborted && version === generation) {
      error.value = cause instanceof Error ? cause.message : String(cause)
      uncertain.value = !(cause instanceof CarlaRuntimeNotSubmitted)
    }
  } finally {
    if (controller === owned) { controller = null; writing = false; if (!disposed) busy.value = false }
  }
}
onMounted(() => { void refresh() })
onBeforeUnmount(() => { disposed = true; generation++; controller?.abort() })
</script>

<template>
  <AwPanel title="CARLA启动与连接" subtitle="显式操作现有引擎服务">
    <div class="runtime-panel" data-testid="carla-runtime-panel">
      <div class="runtime-actions"><AwButton :disabled="busy" data-testid="runtime-refresh" @click="refresh">刷新运行状态</AwButton><AwButton :disabled="!canStart" data-testid="runtime-start" @click="execute('start')">启动CARLA后台</AwButton><AwButton :disabled="!canConnect" data-testid="runtime-connect" @click="execute('connect')">连接CARLA会话</AwButton></div>
      <dl><dt>后台进程</dt><dd>{{ runtime ? runtime.running ? '已观测到运行' : '未观测到运行' : '待刷新确认' }}</dd><dt>RPC</dt><dd>{{ runtime ? runtime.rpc_port_open ? '端口可用' : '端口未开放' : '待确认' }}</dd><dt>渲染画质</dt><dd data-testid="runtime-render">{{ runtime?.render ? `${runtime.render.quality_level} · ${runtime.render.width}x${runtime.render.height}@${runtime.render.fps}（${runtime.render.profile}）` : '待刷新确认' }}</dd><dt>当前会话</dt><dd>{{ connected ? '已连接 · 保留当前世界' : '未确认连接' }}</dd><dt v-if="status?.phase">引擎阶段</dt><dd v-if="status?.phase">{{ status.phase }}<template v-if="status.phase_detail"> · {{ status.phase_detail }}</template></dd><dt v-if="operation">后台操作</dt><dd v-if="operation">{{ operation.detail || operation.name }} · {{ operation.status }}</dd></dl>
      <p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="message" class="hint" role="status">{{ message }}</p>
      <p v-if="locked" class="hint">统一Run正在持有或核验世界控制权，启动与连接已禁用。</p>
      <p v-if="uncertain" class="warning">操作结果尚未确认；请只读刷新核对，不会自动重发。</p>
      <p v-if="queued" class="hint">后台操作仍在排队或执行，请等待真实结果。</p>
      <p v-if="runtime?.last_error" class="error">{{ runtime.last_error }}</p>
      <p class="hint">打开面板只读取状态。连接按钮仅在当前未连接且RPC可用时开放；点击后会建立或恢复车辆和传感器，已有会话使用下方车辆控制。</p>
    </div>
  </AwPanel>
</template>

<style scoped>
.runtime-panel { display: flex; flex-direction: column; gap: 10px; }.runtime-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }dl { display: grid; grid-template-columns: 90px minmax(0,1fr); gap: 8px; margin: 0; font-size: 12px; }dt { color: var(--aw-color-text-secondary); }dd { margin: 0; overflow-wrap: anywhere; }.hint { margin: 0; color: var(--aw-color-text-secondary); font-size: 12px; line-height: 1.7; }.error { margin: 0; color: var(--aw-color-danger); font-size: 12px; }.warning { margin: 0; color: var(--aw-color-warning); font-size: 12px; }
</style>
