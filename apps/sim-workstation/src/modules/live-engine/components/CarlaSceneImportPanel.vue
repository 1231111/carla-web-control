<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { api, ApiResponseError, type NativeScenarioCapture, type OpenDriveLoadReceipt, type StandardSceneFile } from '../../../api'
import { AwButton, AwPanel, confirmDialog } from '../../../shared/components'
import { isImportedNative, previewSceneFile, type ScenePreview } from '../services/sceneImport'
import { fetchEngineGateway } from '../services/engineGateway'

const props = defineProps<{ locked?: boolean; worldId?: string | null }>()
const emit = defineEmits<{ imported: [scene: NativeScenarioCapture]; changed: []; loadingMap: [value: boolean] }>()
const preview = shallowRef<ScenePreview | null>(null)
const file = shallowRef<File | null>(null)
const sources = shallowRef<StandardSceneFile[]>([])
const error = ref(''), message = ref(''), listed = ref(false), saved = ref(false)
const busy = ref<'read' | 'save' | 'list' | null>(null)
const pendingKey = 'aistar.opendrive.pending.v1'
const pollIntervalMs = 1500
const automaticCheckWindowMs = 60000
const pending = shallowRef<{ sha256: string; requestId: string } | null>(null)
const loadingMap = ref(false), checking = ref(false)
const mapLocked = computed(() => loadingMap.value || pending.value !== null)
const rejectedBeforeLoad = new Set(['opendrive_execution_disabled', 'opendrive_gateway_unsupported',
  'gateway_busy', 'gateway_execution_key', 'gateway_configuration', 'gateway_execution_unreachable'])
watch(mapLocked, value => emit('loadingMap', value), { immediate: true })
let mapController: AbortController | undefined
let poll: ReturnType<typeof setTimeout> | undefined
let automaticCheckDeadline = 0
let alive = true
let generation = 0
let controller: AbortController | undefined

function savePending(value: typeof pending.value) {
  if (value) sessionStorage.setItem(pendingKey, JSON.stringify(value))
  else sessionStorage.removeItem(pendingKey)
  pending.value = value
  automaticCheckDeadline = 0
  clearTimeout(poll)
}

function scheduleMapCheck() {
  clearTimeout(poll)
  const now = performance.now()
  if (!automaticCheckDeadline) automaticCheckDeadline = now + automaticCheckWindowMs
  if (now + pollIntervalMs >= automaticCheckDeadline) {
    message.value = ''
    error.value = '仍未确认加载结果。可按原请求继续只读核对。'
    return
  }
  poll = setTimeout(() => void checkMap(), pollIntervalMs)
}

function acceptReceipt(value: OpenDriveLoadReceipt, requested: NonNullable<typeof pending.value>) {
  if (value?.requestId !== requested.requestId || value.sha256 !== requested.sha256
      || !['pending', 'running', 'succeeded', 'rejected', 'unknown'].includes(value.status)
      || (value.status === 'succeeded' && (!value.world?.worldId || !value.world.mapName
        || !/^[a-f0-9]{64}$/.test(value.world.opendriveSha256)))) {
    throw new Error('路网加载回执与原请求不一致，请只读核对。')
  }
  if (value.status === 'succeeded' || value.status === 'rejected') {
    savePending(null)
    message.value = ''
    if (value.status === 'succeeded') {
      message.value = `CARLA 已生成地图「${value.world!.mapName}」，世界 ${value.world!.worldId}。`
      emit('changed')
    } else error.value = `路网加载被拒绝${value.code ? `（${value.code}）` : ''}。`
  } else if (value.status === 'unknown') {
    message.value = ''
    error.value = `路网加载结果待核对${value.code ? `（${value.code}）` : ''}。`
    if (value.code === 'opendrive_world_unconfirmed' || value.code === 'gateway_outcome_unknown') scheduleMapCheck()
  } else {
    message.value = 'CARLA 正在生成路网。'
    scheduleMapCheck()
  }
}

async function checkMap() {
  const request = pending.value
  if (!request || checking.value || loadingMap.value) return
  clearTimeout(poll)
  checking.value = true
  error.value = ''
  const owned = new AbortController()
  mapController = owned
  let receipt: OpenDriveLoadReceipt
  try {
    receipt = await api.getOpenDriveLoad(request.sha256, request.requestId, owned.signal)
  } catch (cause) {
    if (alive && !owned.signal.aborted) {
      message.value = ''
      error.value = `尚未确认加载结果。 ${cause instanceof Error ? cause.message : ''}`
      if (!(cause instanceof ApiResponseError) || [429, 502, 503, 504].includes(cause.status)) scheduleMapCheck()
    }
    return
  } finally { checking.value = false }
  if (alive && !owned.signal.aborted) {
    try { acceptReceipt(receipt, request) }
    catch (cause) { error.value = cause instanceof Error ? cause.message : String(cause) }
  }
}

function checkMapManually() {
  automaticCheckDeadline = 0
  return checkMap()
}

async function loadMap(source: StandardSceneFile) {
  const worldBefore = props.worldId
  if (props.locked || !worldBefore || mapLocked.value || source.format !== 'OpenDRIVE' || busy.value) return
  loadingMap.value = true
  const owned = new AbortController()
  mapController = owned
  try {
    const confirmed = await confirmDialog({ title: '加载 OpenDRIVE 路网', confirmText: '替换并加载',
      message: `将用「${source.fileName}」替换当前 CARLA 世界。当前车辆和交通参与者会随旧世界结束。` })
    if (!alive || !confirmed || props.locked || props.worldId !== worldBefore) return
    const { session } = await fetchEngineGateway(owned.signal)
    if (!alive || owned.signal.aborted || props.locked || props.worldId !== worldBefore) return
    if (session.source.worldId !== worldBefore) throw new Error('CARLA 世界已变化，请刷新后重新选择。')
    const request = { sha256: source.id, requestId: crypto.randomUUID() }
    const expectedGateway = { gatewayId: session.gatewayId, source: session.source,
      sensors: session.sensors.map(({ kind, sensorId, parentId, generation }) => ({ kind, sensorId, parentId, generation })) }
    error.value = ''; message.value = ''
    savePending(request)
    const value = await api.loadOpenDrive(source.id, { requestId: request.requestId, expectedGateway }, owned.signal)
    if (alive && !owned.signal.aborted) acceptReceipt(value, request)
  } catch (cause) {
    if (alive && !owned.signal.aborted) {
      if (pending.value && cause instanceof ApiResponseError && ([400, 403, 404, 409, 413, 422].includes(cause.status)
          || cause.status === 503 && rejectedBeforeLoad.has(cause.message))) {
        savePending(null)
      }
      error.value = pending.value ? '尚未确认加载结果，请按原请求只读核对。' : (cause instanceof Error ? cause.message : String(cause))
      if (pending.value) scheduleMapCheck()
    }
  } finally { loadingMap.value = false }
}

async function selectFile(event: Event) {
  if (busy.value === 'save') return
  const input = event.target as HTMLInputElement
  const next = input.files?.[0]
  input.value = ''
  if (!next) return
  const current = ++generation
  controller?.abort()
  file.value = next; preview.value = null; error.value = ''; message.value = ''; saved.value = false; busy.value = 'read'
  try {
    const result = await previewSceneFile(next)
    if (current === generation) preview.value = result
  } catch (cause) {
    if (current === generation) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (current === generation) busy.value = null
  }
}

async function save() {
  const candidate = preview.value, selected = file.value
  if (busy.value || saved.value || !candidate || !selected) return
  const current = ++generation
  controller = new AbortController()
  busy.value = 'save'; error.value = ''; message.value = ''
  try {
    if (candidate.kind === 'json') {
      const scene = await api.importScenario(candidate.body, controller.signal)
      if (current !== generation) return
      if (!scene?.id || !scene.currentVersionId) throw new Error('场景服务未返回已保存版本，请在场景库核对')
      saved.value = true
      message.value = `已导入「${scene.name}」v${scene.version}。`
      if (isImportedNative(scene)) emit('imported', scene)
    } else {
      const result = await api.importStandardSceneFile(selected, controller.signal)
      if (current !== generation) return
      if (!/^[a-f0-9]{64}$/.test(result?.id) || result.format !== candidate.format || result.bytes !== selected.size) {
        throw new Error('源文件导入回执不完整，请刷新源文件列表核对')
      }
      saved.value = true
      sources.value = [result, ...sources.value.filter(s => s.id !== result.id)]
      message.value = '源文件已保存，可下载原件。'
    }
  } catch (cause) {
    if (current === generation) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (current === generation) busy.value = null
  }
}

async function refreshSources() {
  if (busy.value) return
  const current = ++generation
  controller = new AbortController()
  busy.value = 'list'; error.value = ''
  try {
    const result = await api.listStandardSceneFiles(controller.signal)
    if (current === generation) { sources.value = result.files; listed.value = true }
  } catch (cause) {
    if (current === generation) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (current === generation) busy.value = null
  }
}
onMounted(() => {
  try {
    const savedRequest = JSON.parse(sessionStorage.getItem(pendingKey) ?? 'null')
    if (savedRequest && typeof savedRequest.requestId === 'string' && /^[a-f0-9]{64}$/.test(savedRequest.sha256)) {
      pending.value = { requestId: savedRequest.requestId, sha256: savedRequest.sha256 }
      void checkMap()
    }
  } catch { /* Source import remains available when browser storage is disabled. */ }
})
onBeforeUnmount(() => { alive = false; ++generation; controller?.abort(); mapController?.abort(); clearTimeout(poll) })
</script>
<template>
  <AwPanel title="场景导入">
    <div class="scene-import" data-testid="carla-scene-import">
      <label>选择场景文件<input type="file" accept=".json,.xosc,.xodr" :disabled="busy === 'save'" @change="selectFile" /></label>
      <p class="hint">平台 JSON 可导入场景库。OpenDRIVE 保存后可生成 CARLA 路网。OpenSCENARIO 可预览和下载原件。</p>
      <p v-if="preview" class="preview" data-testid="scene-preview"><strong>{{ preview.title }}</strong><span>{{ preview.summary }}</span><span v-if="preview.map">地图 · {{ preview.map }}</span></p>
      <div class="actions">
        <AwButton :disabled="!!busy || !preview || saved" @click="save">{{ preview?.kind === 'xml' ? '保存标准源文件' : '导入场景库' }}</AwButton>
        <AwButton :disabled="!!busy" @click="refreshSources">查看已存标准文件</AwButton>
      </div>
      <p v-if="message" role="status">{{ message }}</p><p v-if="error" role="alert">{{ error }}</p>
      <div v-if="pending" class="actions">
        <span class="hint">加载请求 {{ pending.requestId }}</span>
        <AwButton :disabled="checking || loadingMap" @click="checkMapManually">核对加载状态</AwButton>
      </div>
      <p v-if="listed && !sources.length" class="hint">尚无已存标准文件。</p>
      <ul v-if="sources.length" aria-label="已存标准文件"><li v-for="source in sources" :key="source.id">
        <span>{{ source.fileName }} · {{ source.format }} {{ source.revision }}</span>
        <a :href="`/api/v1/scenarios/source-files/${encodeURIComponent(source.id)}/original`" :download="source.fileName">下载原件</a>
        <AwButton v-if="source.format === 'OpenDRIVE'" data-testid="load-opendrive"
          :disabled="props.locked || !props.worldId || !!busy || mapLocked" @click="loadMap(source)">加载到 CARLA</AwButton>
      </li></ul>
    </div>
  </AwPanel>
</template>
<style scoped>
.scene-import,.preview,label { display: grid; gap: 8px; }
.scene-import { font-size: 13px; }.scene-import p { margin: 0; line-height: 1.55; }
.actions,li { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.hint { color: var(--aw-color-text-secondary); }.preview,li { overflow-wrap: anywhere; }
input { max-width: 100%; }.scene-import ul { padding: 0; display: grid; gap: 6px; max-height: 180px; overflow: auto; }
.scene-import a { color: var(--aw-color-primary); }[role="alert"] { color: var(--aw-color-danger); }
</style>
