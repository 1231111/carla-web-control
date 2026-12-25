<script setup lang="ts">
import { onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { api } from '../api/index'
import { type NativeScenarioCapture, type StandardSceneFile } from '../../scenarios/contracts/index'
import { AwButton, AwPanel } from '../../../shared/components'
import { isImportedNative, previewSceneFile, type ScenePreview } from '../services/sceneImport'
import { useOpenDriveLoad } from '../services/useOpenDriveLoad'

const props = defineProps<{ locked?: boolean; worldId?: string | null }>()
const emit = defineEmits<{ imported: [scene: NativeScenarioCapture]; changed: []; loadingMap: [value: boolean] }>()
const preview = shallowRef<ScenePreview | null>(null)
const file = shallowRef<File | null>(null)
const sources = shallowRef<StandardSceneFile[]>([])
const error = ref(''), message = ref(''), listed = ref(false), saved = ref(false)
const busy = ref<'read' | 'save' | 'list' | null>(null)
let generation = 0
let controller: AbortController | undefined
const { pending, mapLocked, loadingMap, checking, loadMap, checkMapManually } = useOpenDriveLoad({
  worldId: () => props.worldId,
  locked: () => !!props.locked || !!busy.value,
  message, error, changed: () => emit('changed'),
})
watch(mapLocked, value => emit('loadingMap', value), { immediate: true })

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
async function downloadSource(source: StandardSceneFile) {
  if (busy.value) return
  error.value = ''
  try { await api.downloadStandardSceneFile(source.id, source.fileName) }
  catch (cause) { error.value = cause instanceof Error ? cause.message : String(cause) }
}
onBeforeUnmount(() => { ++generation; controller?.abort() })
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
        <a href="#" @click.prevent="downloadSource(source)">下载原件</a>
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
