<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { api } from '../api/index'
import { type CarlaVersionFamily, type CarlaVersionStatus } from '../contracts/index'
import { AwButton } from '../../../shared/components'

const props = defineProps<{ active: boolean; runLocked: boolean; controlBusy: boolean }>()
const emit = defineEmits<{ (event: 'switching', value: boolean): void }>()
const status = shallowRef<CarlaVersionStatus | null>(null)
const target = ref<CarlaVersionFamily | null>(null)
const busy = ref(false)
const submitting = ref(false)
const error = ref('')
const fresh = ref(false)
const switching = computed(() => status.value?.operation?.state === 'switching')
const confirmedRunning = computed(() => {
  const version = status.value?.runningVersion
  if (!version || !target.value) return false
  return version === target.value || version.startsWith(target.value + '.') || version.startsWith(target.value + '-')
})
const canApply = computed(() => fresh.value && !busy.value && !switching.value && !props.runLocked && !props.controlBusy
  && status.value?.versions.some(item => item.version === target.value && item.installed)
  && !(confirmedRunning.value && target.value === status.value?.selectedVersion))
const actionLabel = computed(() => {
  if (submitting.value || switching.value) return '正在切换引擎…'
  if (!target.value) return '应用版本'
  if (confirmedRunning.value) return target.value === status.value?.selectedVersion ? '当前版本已运行' : '设为启动版本'
  return status.value?.runningVersion ? '切换并重启引擎' : '启动所选版本'
})

let controller: AbortController | null = null
let timer: ReturnType<typeof setTimeout> | undefined
watch(() => submitting.value || switching.value, value => emit('switching', value))

async function load(apply = false) {
  if (busy.value || (apply && !canApply.value)) return
  const owned = new AbortController()
  controller = owned
  clearTimeout(timer)
  busy.value = true
  submitting.value = apply
  error.value = ''
  try {
    const next = apply && target.value
      ? await api.selectCarlaVersion(target.value, owned.signal)
      : await api.getCarlaVersions(owned.signal)
    if (owned.signal.aborted) return
    if (!Array.isArray(next?.versions) || !next.versions.every(item =>
      (item.version === '0.9' || item.version === '1.0') && typeof item.installed === 'boolean')
      || !next.versions.some(item => item.version === next.selectedVersion)
      || !(next.runningVersion === null || typeof next.runningVersion === 'string')
      || !(next.operation === null || ['idle', 'switching', 'succeeded', 'failed'].includes(next.operation?.state))) {
      throw new Error('管理服务返回的引擎版本状态不完整，请刷新。')
    }
    if (!target.value || target.value === status.value?.selectedVersion) target.value = next.selectedVersion
    status.value = next
    fresh.value = true
  } catch (cause) {
    if (owned.signal.aborted) return
    fresh.value = false
    error.value = cause instanceof Error && cause.name !== 'AbortError' ? cause.message : '请求超时，请刷新版本状态。'
  } finally {
    if (!owned.signal.aborted) {
      busy.value = false
      submitting.value = false
      // The gateway can briefly reconnect after the launcher has confirmed the new server.
      const awaitingRpc = status.value?.operation?.state === 'succeeded' && !status.value.runningVersion
      if (props.active && (switching.value || awaitingRpc)) timer = setTimeout(() => void load(), 2000)
    }
  }
}

watch(() => props.active, active => { if (active) void load() }, { immediate: true })
onBeforeUnmount(() => {
  controller?.abort()
  clearTimeout(timer)
})
</script>

<template>
  <section class="version-panel" aria-label="CARLA 引擎版本" data-testid="carla-version-panel">
    <div class="observations">
      <dl>
        <dt>实际运行</dt><dd data-testid="carla-version-running">{{ fresh && status?.runningVersion ? 'CARLA ' + status.runningVersion : '尚未确认' }}</dd>
        <dt>启动版本</dt><dd>{{ fresh && status ? 'CARLA ' + status.selectedVersion : '尚未确认' }}</dd>
      </dl>
      <AwButton size="small" :disabled="busy" @click="load()">刷新版本状态</AwButton>
    </div>
    <fieldset :disabled="busy || switching || runLocked || controlBusy || !fresh">
      <legend>选择引擎版本</legend>
      <label v-for="item in status?.versions" :key="item.version">
        <input v-model="target" type="radio" name="carla-version" :value="item.version" :disabled="!item.installed">
        <span>CARLA {{ item.version }}</span><small>{{ item.installed ? '已安装' : '未安装' }}</small>
      </label>
    </fieldset>
    <p v-if="runLocked" class="hint">当前 Run 正在使用或核验仿真世界，结束 Run 并释放控制权后可切换版本。</p>
    <p v-else-if="fresh && status?.runningVersion && target && !confirmedRunning && !switching" class="hint">
      切换将重启本机 CARLA 和执行网关，当前仿真世界会关闭。
    </p>
    <AwButton variant="primary" :disabled="!canApply" data-testid="carla-version-apply" @click="load(true)">{{ actionLabel }}</AwButton>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="status?.operation && status.operation.state !== 'idle'" :class="{ error: status.operation.state === 'failed' }" aria-live="polite">
      {{ status.operation.message }}
    </p>
  </section>
</template>

<style scoped>
.version-panel { display: grid; gap: 14px; font-size: 13px; }
.observations { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }
dl { display: grid; grid-template-columns: auto 1fr; gap: 7px 14px; margin: 0; }
dt, small, .hint { color: var(--aw-color-text-secondary); }
dd, p { margin: 0; }
fieldset { min-width: 0; margin: 0; border: 1px solid var(--aw-color-border); border-radius: var(--aw-radius-md); padding: 6px 12px; }
legend { padding: 0 4px; }
label { display: flex; align-items: center; gap: 8px; padding: 6px 0; }
small { margin-left: auto; }
.hint, .error { line-height: 1.6; }
.error { color: var(--aw-color-danger); }
</style>
