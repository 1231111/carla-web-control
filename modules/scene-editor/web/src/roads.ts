/** Road geometry comes from validated OpenDRIVE, never from decorative streets. */
import { computed, onScopeDispose, ref, shallowRef, toRaw, watch } from 'vue'

export type TemplateId = 'straight' | 'curve' | 'cross' | 't-junction' | 'roundabout' | 'merge'
export interface RoadParameters {
  template: TemplateId; lengthM?: number; radiusM?: number; approachLengthM?: number
  lanesPerDirection: number; laneWidthM: number; shoulderWidthM?: number
  sidewalkWidthM?: number; marking?: 'solid' | 'broken' | 'none'
  signals: { x: number; y: number; z: number; yawDeg: number }[]
}
export interface FrictionSegment { roadId: string; startM: number; endM: number; roadMu: number }
export interface RoadRequest { parameters: RoadParameters; roadMu: number; segments: FrictionSegment[] }
export interface RoadReference {
  schemaVersion: 'aw-hil.road-reference/1'; source: 'opendrive'; fileSha256: string
  sourceFileId: string; roadMu: number; segments: FrictionSegment[]; parameters?: RoadParameters
}
export type XY = [number, number]
export interface LanePreview {
  id: number; type: string; widthM: number; marking: string
  centerline: XY[]; leftEdge: XY[]; rightEdge: XY[]
}
export interface RoadPreviewData {
  roads: { id: string; name: string; junctionId: string; lengthM: number
    centerline: XY[]; lanes: LanePreview[] }[]
  signals: { x: number; y: number; z: number; yawDeg: number }[]
}
export interface RoadArtifact {
  road: RoadReference; xodr: string; sha256: string; preview: RoadPreviewData
  sourceXodr?: string; sourceXodrSha256?: string; sourceTool?: string; sourceToolVersion?: string
  validation: { passed: boolean; sha256: string; checks: { name: string; passed: boolean; detail?: string }[]
    roads: number; lengthM: number; junctions: number; connections: number }
  storageVerified: boolean; engineVerified: false
}
export interface RoadTemplate { id: TemplateId; name: string; defaults: RoadRequest }

export function meshStrip(left: XY[], right: XY[], elevation = 0): Float32Array {
  if (left.length !== right.length || left.length < 2) throw new Error('车道边缘采样不一致')
  const out: number[] = []
  for (let i = 0; i < left.length - 1; i++) {
    for (const p of [left[i]!, right[i]!, left[i + 1]!, right[i]!, right[i + 1]!, left[i + 1]!]) {
      if (!p.every(Number.isFinite)) throw new Error('道路预览含非法坐标')
      out.push(p[0], elevation, -p[1])
    }
  }
  return new Float32Array(out)
}

export function geometryBounds(preview: RoadPreviewData) {
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity
  for (const road of preview.roads) for (const lane of road.lanes) {
    for (const edge of [lane.leftEdge, lane.rightEdge]) for (const [x, y] of edge) {
      minX = Math.min(minX, x); maxX = Math.max(maxX, x)
      minY = Math.min(minY, y); maxY = Math.max(maxY, y)
    }
  }
  if (minX === Infinity) return null
  return { x: (minX + maxX) / 2, y: (minY + maxY) / 2, span: Math.max(maxX - minX, maxY - minY, 20) }
}

/** Handles adjust the template's actual dimensions, never an unrelated drawn curve. */
export function resizeFromHandle(request: RoadRequest, handle: 'length' | 'radius' | 'approach', value: number) {
  if (!Number.isFinite(value)) throw new Error('道路尺寸必须是有限数值')
  const next = structuredClone(toRaw(request))
  const field = { length: 'lengthM', radius: 'radiusM', approach: 'approachLengthM' } as const
  next.parameters[field[handle]] = Math.round(value * 100) / 100
  return next
}

const contract = 'aw-hil.road-authoring/1'
const base = '/api/v1/scene-editor/roads'
const encoder = new TextEncoder()

async function sha256(bytes: Uint8Array) {
  if (!globalThis.crypto?.subtle) throw new Error('无法核对道路摘要，请通过安全连接或本机地址打开编辑器')
  const hash = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, '0')).join('')
}

export async function readRoadFile(file: File) {
  if (!file.name.toLowerCase().endsWith('.xodr') || !file.size || file.size > 2 * 1024 * 1024)
    throw new Error('请选择非空且不超过 2 MiB 的 OpenDRIVE 原件')
  const bytes = new Uint8Array(await file.arrayBuffer())
  let xodr: string
  try {
    // Preserve a leading U+FEFF as data so encoding the XML reproduces the uploaded bytes.
    xodr = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes)
  } catch { throw new Error('道路原件含无效 UTF-8 字节，请检查文件编码') }
  return { xodr, sha256: await sha256(bytes) }
}

class RoadRejected extends Error {}

async function send(path: string, payload: unknown, signal: AbortSignal) {
  // Identity comes from the authenticated same-origin gateway, never a browser-supplied role.
  return fetch(base + path, {
    method: payload === undefined ? 'GET' : 'POST', credentials: 'same-origin', redirect: 'error',
    signal: AbortSignal.any([signal, AbortSignal.timeout(35_000)]),
    headers: payload === undefined ? {} : { 'content-type': 'application/json' },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  })
}

async function roadCall<T>(path: string, payload: unknown, signal: AbortSignal): Promise<T> {
  const response = await send(path, payload, signal)
  const result = await response.json()
  if (!response.ok || result.code !== 0) {
    const issues = (result.issues || []).map((i: { field: string; message: string }) => `${i.field}：${i.message}`).join('；')
    const message = response.status === 401 ? '未接入有效的主平台登录身份，无法保存原件'
      : (result.message || `道路服务拒绝请求（${response.status}）`) + (issues ? `。${issues}` : '')
    if (result.outcomeUnknown === false && response.status === result.code) throw new RoadRejected(message)
    throw new Error(message)
  }
  if (result.data?.contract !== contract || result.data.engineVerified !== false)
    throw new Error('道路服务回执版本或引擎标识不符')
  return result.data as T
}

function sameValue(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false
  const entries = Object.entries(a)
  return entries.length === Object.keys(b).length && entries.every(([key, value]) =>
    Object.prototype.hasOwnProperty.call(b, key) && sameValue(value, (b as Record<string, unknown>)[key]))
}

async function verifyPreview(result: RoadArtifact, input: RoadRequest, source?: { xodr: string; sha256: string }) {
  const { road, validation, preview, xodr, sha256: digest } = result
  if (typeof xodr !== 'string' || !xodr || digest !== await sha256(encoder.encode(xodr))
      || result.storageVerified !== false || road?.schemaVersion !== 'aw-hil.road-reference/1'
      || road.source !== 'opendrive' || road.fileSha256 !== digest || road.sourceFileId !== digest
      || validation?.sha256 !== digest || validation.passed !== true || !validation.checks?.length
      || !validation.checks.every(c => c.passed === true)
      || !preview?.roads?.length || preview.roads.length !== validation.roads
      || road.roadMu !== input.roadMu || !sameValue(road.segments, input.segments)
      || (source ? source.xodr !== xodr || source.sha256 !== digest || road.parameters !== undefined
        : !sameValue(road.parameters, input.parameters) || !result.sourceToolVersion || !result.sourceXodr
          || result.sourceXodrSha256 !== await sha256(encoder.encode(result.sourceXodr))))
    throw new Error('道路原件、参数、校验或摘要不一致，禁止保存和导出')
}

export async function roadDownload(artifact: RoadArtifact, signal: AbortSignal) {
  const { xodr, road, sha256: digest } = artifact
  const response = await send('/export', { xodr, road }, signal)
  if (!response.ok) throw new Error((await response.json()).message || '道路导出校验失败')
  const bytes = new Uint8Array(await response.arrayBuffer()), expected = encoder.encode(xodr)
  if (response.headers.get('X-Road-Contract') !== contract || response.headers.get('X-Road-Sha256') !== digest
      || bytes.length !== expected.length || !expected.every((b, i) => bytes[i] === b) || await sha256(bytes) !== digest)
    throw new Error('导出文件与校验原件不一致，已取消下载')
  return { blob: new Blob([bytes], { type: 'application/xml' }), name: `道路-${digest.slice(0, 12)}.xodr` }
}

function describe(error: unknown, fallback: string) {
  return error instanceof Error && !(error instanceof TypeError || error instanceof SyntaxError || error instanceof DOMException)
    ? error.message : fallback
}

export function useRoadDraft() {
  const templates = shallowRef<RoadTemplate[]>([]), request = ref<RoadRequest | null>(null)
  const artifact = shallowRef<RoadArtifact | null>(null), external = shallowRef<File | null>(null)
  const message = ref('正在读取道路工具契约…'), error = ref(''), writeError = ref('')
  const busy = ref(false), storing = ref(false), stale = ref(true), connecting = ref(false)
  const usable = computed(() => !!artifact.value && !stale.value && !busy.value)
  const controller = new AbortController(), { signal } = controller
  let timer: ReturnType<typeof setTimeout> | undefined, revision = 0

  function choose(id: string) {
    const entry = templates.value.find(t => t.id === id)
    if (!entry) return
    external.value = null
    request.value = structuredClone(entry.defaults)
  }
  async function loadTemplates() {
    if (connecting.value || signal.aborted) return
    connecting.value = true; error.value = ''
    message.value = '正在连接道路服务并读取模板…'
    try {
      const result = await roadCall<{ templates: RoadTemplate[] }>('/templates', undefined, signal)
      if (signal.aborted) return
      if (!result.templates?.length) throw new Error('未登记道路模板')
      templates.value = result.templates
      if (!request.value) choose(result.templates[0]!.id)
      message.value = '道路服务已连接，可选择模板或继续编辑当前参数。'
    } catch (e) {
      if (!signal.aborted) error.value = message.value = describe(e, '道路服务不可用')
    } finally {
      connecting.value = false
    }
  }

  // Invalidate immediately, including when the user returns to a previously valid value.
  // Only one generation or import runs at a time. Superseded results never replace the preview.
  watch([request, external], () => {
    ++revision
    stale.value = true; error.value = ''
    clearTimeout(timer)
    if (!busy.value) timer = setTimeout(() => { void generate() }, 350)
  }, { deep: true, flush: 'sync' })
  async function generate() {
    if (!request.value || busy.value || signal.aborted) return
    clearTimeout(timer)
    busy.value = stale.value = true; error.value = ''
    const version = revision, file = external.value
    const current = () => !signal.aborted && version === revision
    message.value = file ? '正在校验外部道路原件…' : '正在生成并校验真实路网…'
    try {
      const input = structuredClone(toRaw(request.value))
      const source = file ? await readRoadFile(file) : undefined
      if (!current()) return
      const result = await roadCall<RoadArtifact>(source ? '/import' : '/generate',
        source ? { ...source, roadMu: input.roadMu, segments: input.segments } : input, signal)
      if (!current()) return
      await verifyPreview(result, input, source)
      if (!current()) return
      artifact.value = result; stale.value = false
      message.value = (file ? '外部道路原件已校验。' : `已校验 ${result.validation.roads} 条道路、${result.validation.connections} 个连接。`) + '尚未保存原件，CARLA 加载未验。'
    } catch (e) {
      if (current()) {
        error.value = describe(e, '道路服务不可用或请求超时')
        message.value = '本次道路校验失败，禁止保存和导出。'
      }
    } finally {
      busy.value = false
      if (!signal.aborted && version !== revision) void generate()
    }
  }
  async function store() {
    const target = artifact.value
    if (!target || !usable.value || storing.value || signal.aborted) return
    storing.value = true
    try {
      const result = await roadCall<Pick<RoadArtifact, 'storageVerified' | 'road' | 'sha256'>>('/store',
        { xodr: target.xodr, road: target.road }, signal)
      if (result.storageVerified !== true || result.sha256 !== target.sha256 || !sameValue(result.road, target.road))
        throw new Error('保存回执与提交原件不一致')
      if (signal.aborted || artifact.value !== target || !usable.value) return
      artifact.value = { ...target, storageVerified: true }
      message.value = '主平台原件已保存并逐字节读回核验。此操作未创建场景或加载引擎。'
    } catch (e) {
      if (!signal.aborted) writeError.value = `原件 ${target.sha256.slice(0, 12)} · ` +
        (e instanceof RoadRejected ? e.message : '保存结果未知，请先按摘要核对主平台原件，禁止自动重发。')
    } finally { storing.value = false }
  }
  async function exportRoad() {
    const target = artifact.value
    if (!target || !usable.value || storing.value || signal.aborted) return
    storing.value = true; error.value = ''
    try {
      const file = await roadDownload(target, signal)
      if (!signal.aborted && artifact.value === target && usable.value) return file
    } catch (e) {
      if (!signal.aborted && artifact.value === target) error.value = describe(e, '道路导出失败或请求超时')
    } finally { storing.value = false }
  }
  onScopeDispose(() => { clearTimeout(timer); controller.abort() })
  return { templates, request, external, artifact, stale, usable, busy, storing, connecting, message, error, writeError,
    choose, loadTemplates, generate, store, exportRoad }
}
