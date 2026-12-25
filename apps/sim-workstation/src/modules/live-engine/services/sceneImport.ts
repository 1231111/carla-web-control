import { validateSnapshot } from '../../simulation/models/scene'
import type { NativeScenarioCapture, ScenarioDetail, StandardSceneFile } from '../../scenarios/contracts/index'

export const NATIVE_SCENE = 'carla-native-bind-existing/1.0'
const MAX_BYTES = 16 * 1024 * 1024
type Fields = Record<string, unknown>
export type ScenePreview =
  | { kind: 'json'; title: string; map: string; summary: string; body: Fields }
  | { kind: 'xml'; title: string; map: string; summary: string; format: StandardSceneFile['format'] }

const object = (value: unknown): value is Fields =>
  !!value && typeof value === 'object' && !Array.isArray(value)

export function isImportedNative(scene: ScenarioDetail | NativeScenarioCapture): scene is NativeScenarioCapture {
  return scene.snapshot.schemaVersion === NATIVE_SCENE
}

function previewJson(raw: string): ScenePreview {
  let parsed: unknown
  try { parsed = JSON.parse(raw) } catch { throw new Error('JSON 语法有误') }
  if (!object(parsed)) throw new Error('请选择平台场景 JSON 或导出文件')
  let body = parsed
  if ('scenario' in parsed) {
    if (!object(parsed.scenario)) throw new Error('导出文件的 scenario 需要是场景对象')
    const unknown = Object.keys(parsed).filter(k => !['scenario', 'versions', 'format', 'formatVersion', 'exportedAt'].includes(k))
    if (unknown.length) throw new Error(`导出文件含未知字段 ${unknown.join('、')}`)
    body = parsed.scenario
  }
  if (object(body.snapshot) && body.snapshot.schemaVersion === NATIVE_SCENE && 'profileHash' in body) {
    const { snapshot, profileHash, observedAt, limitations, ...extra } = body
    if (Object.keys(extra).length) throw new Error('原生快照捕获文件含未知字段')
    body = { snapshot, capture: { profileHash, observedAt, limitations } }
  }
  // A standalone snapshot can also be selected directly from a capture.
  if ('schemaVersion' in body) {
    const meta = object(body.metadata) ? body.metadata : {}
    body = { name: meta.name, snapshot: body }
  }
  const snapshot = body.snapshot
  if (snapshot === undefined && typeof body.name === 'string' && body.name.trim()) {
    if (body.map !== undefined && (!object(body.map) || typeof body.map.mapId !== 'string')) {
      throw new Error('旧版场景的 map.mapId 无效')
    }
    return { kind: 'json', title: body.name, map: object(body.map) ? String(body.map.mapId) : '',
      summary: '旧版场景仅含元数据，导入将按平台默认值生成 v1 快照', body }
  }
  if (!object(snapshot) || !object(snapshot.map)) throw new Error('文件缺少可验证的场景 snapshot 或 map')
  const name = typeof body.name === 'string' && body.name.trim() ? body.name
    : object(snapshot.metadata) && typeof snapshot.metadata.name === 'string' ? snapshot.metadata.name : ''
  if (!name) throw new Error('文件缺少场景名称')
  let summary: string, map: string
  if (snapshot.schemaVersion === NATIVE_SCENE) {
    if (snapshot.mode !== 'bind-existing' || typeof snapshot.map.nativeName !== 'string'
        || !object(snapshot.identity) || !object(snapshot.identity.source)
        || typeof snapshot.identity.gatewayId !== 'string' || typeof snapshot.identity.source.worldId !== 'string'
        || !Array.isArray(snapshot.nativeSensors)) throw new Error('原生场景的网关、世界或传感器绑定不完整')
    map = snapshot.map.nativeName
    summary = `绑定世界 ${snapshot.identity.source.worldId} · ${snapshot.nativeSensors.length} 个原生传感器`
  } else {
    const issues = validateSnapshot(snapshot)
    if (issues.length) throw new Error(issues.slice(0, 3).map(i => `${i.field} · ${i.message}`).join('，'))
    map = String(snapshot.map.mapId)
    summary = `平台场景 · ${Array.isArray(snapshot.traffic) ? snapshot.traffic.length : 0} 个交通参与者`
  }
  // Preserve content and references. Normalize only the envelope around a bare snapshot.
  const scenario: Fields = { ...body, name }
  if (!scenario.map && snapshot.schemaVersion !== NATIVE_SCENE) Object.assign(scenario, { map: { mapId: map } })
  if (!scenario.environment && object(snapshot.environment)) Object.assign(scenario, { environment: snapshot.environment })
  return { kind: 'json', title: name, map, summary, body: scenario }
}

function previewXml(fileName: string, raw: string, format: StandardSceneFile['format']): ScenePreview {
  if (/<!DOCTYPE\s|<!ENTITY\s/i.test(raw)) throw new Error('场景文件不接受 DTD 或实体声明')
  const root = new DOMParser().parseFromString(raw, 'application/xml').documentElement
  if (root.localName !== format || root.getElementsByTagName('parsererror').length) throw new Error(`需要有效的 ${format} XML 文件`)
  const children = Array.from(root.children)
  const header = children.find(el => el.localName === (format === 'OpenDRIVE' ? 'header' : 'FileHeader'))
  const major = header?.getAttribute('revMajor'), minor = header?.getAttribute('revMinor')
  if (!major?.match(/^\d{1,3}$/) || !minor?.match(/^\d{1,3}$/)) throw new Error('文件头缺少有效的 revMajor / revMinor')
  let map = '', details: string
  if (format === 'OpenDRIVE') {
    const roads = children.filter(el => el.localName === 'road').length
    if (!roads) throw new Error('路网文件至少需要一条 road')
    details = `${roads} 条道路 · ${children.filter(el => el.localName === 'junction').length} 个路口`
  } else {
    const board = children.find(el => el.localName === 'Storyboard')
    if (!board) throw new Error('场景文件缺少 Storyboard')
    const nested = (parent: string, name: string) => Array.from(children.find(el => el.localName === parent)?.children ?? []).filter(el => el.localName === name)
    map = nested('RoadNetwork', 'LogicFile')[0]?.getAttribute('filepath') ?? ''
    details = `${nested('Entities', 'ScenarioObject').length} 个场景对象 · ${nested('Storyboard', 'Story').length} 段剧情`
  }
  return { kind: 'xml', title: fileName, map, format, summary: `${format} ${Number(major)}.${Number(minor)} · ${details}` }
}

export async function previewSceneFile(file: File): Promise<ScenePreview> {
  if (!file.size || file.size > MAX_BYTES) throw new Error('请选择 1 字节至 16 MiB 的场景文件')
  const extension = file.name.split('.').pop()?.toLowerCase()
  if (!extension || !['json', 'xosc', 'xodr'].includes(extension)) throw new Error('支持 .json、.xosc 和 .xodr 文件')
  const bytes = new Uint8Array(await file.arrayBuffer())
  let encoding = 'utf-8'
  if (bytes[0] === 0xff && bytes[1] === 0xfe || bytes[0] === 60 && bytes[1] === 0) encoding = 'utf-16le'
  else if (bytes[0] === 0xfe && bytes[1] === 0xff || bytes[0] === 0 && bytes[1] === 60) encoding = 'utf-16be'
  else if (extension !== 'json') {
    const header = new TextDecoder().decode(bytes.subarray(0, 256))
    encoding = /^\s*<\?xml\b[^?]*\bencoding\s*=\s*["']([^"']+)["']/i.exec(header)?.[1] ?? encoding
  }
  let raw: string
  try { raw = new TextDecoder(encoding, { fatal: true }).decode(bytes) }
  catch { throw new Error(`无法按 ${encoding} 解码场景文件`) }
  return extension === 'json' ? previewJson(raw) : previewXml(file.name, raw, extension === 'xosc' ? 'OpenSCENARIO' : 'OpenDRIVE')
}
