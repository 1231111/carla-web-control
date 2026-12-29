<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import type { ActorAssetRecord } from './assetTypes'
import type { RoadPreviewData } from './roads'
import type { NativeMapPreview } from './nativeMapPreview'
import type { SceneScript } from './sceneScript'
import { SceneViewportController, type ViewActor, type ViewMode, type ViewStats, type PoseUpdate, type RouteUpdate, type SelectionBox } from './sceneViewport'

const props = defineProps<{
  actors: readonly ViewActor[]
  assets: readonly ActorAssetRecord[]
  road: RoadPreviewData | null
  nativeRoad?: NativeMapPreview | null
  selectedIds: readonly string[]
  readonly?: boolean
  script?: SceneScript
  nativeActorIds?: readonly string[]
}>()
const emit = defineEmits<{
  select: [ids: string[]]
  poses: [updates: PoseUpdate[]]
  route: [update: RouteUpdate]
  error: [message: string]
}>()
const host = ref<HTMLDivElement>()
const mode = ref<ViewMode>('move')
const stats = shallowRef<ViewStats>()
const selection = shallowRef<SelectionBox>()
const failure = ref('')
const poseLocked = computed(() => props.actors.some(actor => props.selectedIds.includes(actor.id) && actor.nativeBinding))
const toolbar = [
  { mode: 'move', label: '移动', hint: '拖动对象移动，按住 Ctrl 或 Shift 多选' },
  { mode: 'rotate', label: '航向', hint: '横向拖动对象调整航向' },
  { mode: 'route', label: '路线', hint: '单击添加路线点，拖动调整，按 Shift 单击已有点删除' },
  { mode: 'box', label: '框选', hint: '拖出选框，按住 Shift 追加选择' },
] as const
const note = computed(() => {
  if (poseLocked.value) return '地图原生灯位姿固定，不支持重定位；自制灯仍可设计编辑，正式运行须原生资格。'
  if (props.readonly && mode.value !== 'box') return '只读 · 单击对象选择，拖动空白区域环视'
  if (props.selectedIds.length > 1 && mode.value === 'move') return `已选 ${props.selectedIds.length} 个 · 拖动任一对象可整体移动`
  if (props.selectedIds.length > 1 && mode.value === 'rotate') return `已选 ${props.selectedIds.length} 个 · 同步调整所选对象航向`
  if (props.selectedIds.length > 1 && mode.value === 'route') return '路线编辑需选择单个交通参与者'
  return toolbar.find(t => t.mode === mode.value)?.hint
})
let viewport: SceneViewportController | undefined
function cancel() { viewport?.cancel() }
function focus(ids: readonly string[] = props.selectedIds) { viewport?.focus(ids) }
function fit() { viewport?.fit() }
function diagnostics() { return viewport?.diagnostics() }
function dropPoint(clientX: number, clientY: number) { return props.readonly ? null : viewport?.dropPoint(clientX, clientY) ?? null }
function report(message: string) { failure.value = message; emit('error', message) }
function choose(tool: ViewMode) {
  mode.value = tool
  viewport?.setMode(tool, !!props.readonly)
}
function sync() {
  viewport?.setActors(props.actors, props.assets, props.nativeActorIds)
  viewport?.select(props.selectedIds)
}
watch([() => props.actors, () => props.assets, () => props.nativeActorIds], sync, { deep: true })
watch([() => props.road, () => props.nativeRoad], ([road, native]) => viewport?.setRoad(native ?? road))
watch(() => props.script, script => viewport?.setScript(script), { deep: true })
watch(() => props.readonly, () => choose('move'))
watch(() => props.selectedIds, ids => viewport?.select(ids), { deep: true })
onMounted(() => {
  try {
    viewport = new SceneViewportController(host.value!, {
      select: ids => emit('select', ids),
      poses: updates => emit('poses', updates),
      route: update => emit('route', update),
      box: value => { selection.value = value },
      error: report,
      stats: value => { stats.value = value },
    })
    choose('move')
    viewport.setRoad(props.nativeRoad ?? props.road)
    viewport.setScript(props.script)
    sync()
  } catch (error) {
    viewport?.dispose()
    viewport = undefined
    report(error instanceof Error ? error.message : '三维视口初始化失败')
  }
})
onBeforeUnmount(() => { viewport?.dispose(); viewport = undefined })
defineExpose({ focus, fit, diagnostics, dropPoint, cancel })
</script>

<template>
  <section class="scene-viewport" data-testid="scene-viewport" :data-stats="JSON.stringify(stats)">
    <div ref="host" class="drawing" />
    <p v-if="nativeActorIds?.length || nativeRoad" class="native-marker-note"><template v-if="nativeRoad">原生行驶车道真实采样（含高程），非引擎渲染画面。 </template><template v-if="nativeActorIds?.length">原生位姿标记，无 GLB 模型预览；箭头是编辑符号，不代表车辆尺寸。</template></p>
    <div class="toolbar" role="toolbar" aria-label="视口工具">
      <button v-for="tool in toolbar" :key="tool.mode" type="button"
        :aria-pressed="mode === tool.mode" :disabled="readonly && tool.mode !== 'box' || poseLocked && (tool.mode === 'move' || tool.mode === 'rotate')"
        :title="tool.hint" :data-testid="'viewport-' + tool.mode" @click="choose(tool.mode)">{{ tool.label }}</button>
      <button type="button" data-testid="viewport-focus" :disabled="!selectedIds.length" @click="focus()">聚焦</button>
      <button type="button" data-testid="viewport-fit" @click="fit">全景</button>
    </div>
    <div v-if="selection" class="selection" :style="{left: selection.x+'px', top: selection.y+'px', width: selection.width+'px', height: selection.height+'px'}" />
    <div class="status"><span>{{ failure || note }}</span><span v-if="stats">{{ stats.pendingCount ? '核验中 ' + stats.pendingCount + ' · ' : '' }}可见 {{ stats.visibleCount }} / {{ actors.length }} · {{ stats.fps.toFixed(1) }} FPS</span></div>
  </section>
</template>

<style scoped>
.scene-viewport{height:100%;width:100%;min-height:0;position:relative;overflow:hidden;background:#101926;color:#e2e8f0;font:12px/1.5 system-ui,sans-serif}
.drawing{position:absolute;inset:0}.drawing :deep(canvas){display:block;width:100%;height:100%;touch-action:none;outline:none}
.toolbar{display:flex;position:absolute;top:12px;left:12px;padding:3px;gap:2px;background:#0b1220df;border:1px solid #334155;border-radius:7px;max-width:calc(100% - 24px);flex-wrap:wrap;justify-content:flex-start;box-shadow:0 5px 16px #0004;backdrop-filter:blur(8px)}
.toolbar button{color:#b9c7d8;font:inherit;white-space:nowrap;background:transparent;border:1px solid transparent;border-radius:4px;cursor:pointer;padding:5px 8px;line-height:1.4}
.toolbar button:hover:enabled{background:#1e293b;color:#f8fafc}.toolbar button[aria-pressed=true]:enabled{background:#1d4ed8;color:white;border-color:#3b82f6}.toolbar button:disabled{opacity:.45;cursor:default}.toolbar button:nth-child(5){margin-left:4px;border-left-color:#334155}
.status{position:absolute;bottom:100px;left:50%;transform:translateX(-50%);pointer-events:none;display:flex;justify-content:space-between;gap:16px;background:#10212be0;padding:6px 12px;border-radius:7px;max-width:calc(100% - 40px);overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.status span:last-child{white-space:nowrap}.selection{pointer-events:none;box-sizing:border-box;position:absolute;background:#3b82f62b;border:1px solid #60a5fa}
@media(max-width:1130px){.toolbar{top:12px;left:10px}.status{left:auto;right:14px;transform:none;max-width:calc(100% - 320px)}}
@media(max-width:760px){.toolbar{left:8px;top:10px;padding:2px;gap:1px;max-width:calc(100% - 220px)}.toolbar button{padding:3px 5px;font-size:10px}.status{right:8px;max-width:calc(100% - 228px);gap:4px;font-size:10px;flex-wrap:wrap}}
</style>
<style scoped>.native-marker-note{position:absolute;left:12px;bottom:145px;margin:0;padding:5px 8px;max-width:calc(100% - 30px);background:#0b1120df;color:#7dd3fc;font-size:11px;pointer-events:none}</style>
