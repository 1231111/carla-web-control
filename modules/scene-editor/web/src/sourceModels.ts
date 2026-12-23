import * as THREE from 'three'
import { disposeAssetModel, parseAssetModel } from './assetPreviewModel'
import { AssetFailure, MAX_ASSET_BYTES, byteSha256, inspectGlb, type ActorAssetDocument, type ActorKind } from './assetTypes'

export interface SourceModel {
  id: string; name: string; kind: ActorKind; url: string; fileName: string; bytes: number; sha256: string
  author: string; origin: string; license: string; licenseReference: string; attribution: string; changes: string; noticeUrl: string
  previewDirection?: readonly [number, number, number]
  additionalTerms?: { label: string; url: string; text: string }
}
export interface SourceModelGeometry {
  min: { x: number; y: number; z: number }; max: { x: number; y: number; z: number }
  editorAxisSize: { x: number; y: number; z: number }; editorAxisCenter: { x: number; y: number; z: number }
  meshCount: number
}
type PendingDimensions = { lengthM: null; widthM: null; heightM: null }
export type SourceModelDraft = Omit<ActorAssetDocument, 'dimensions' | 'collision'> & {
  dimensions: PendingDimensions
  collision: { shape: ''; dimensions: PendingDimensions; center: { x: null; y: null; z: null }; meshSha256: null }
}
export interface SourceModelCandidate { source: SourceModel; document: SourceModelDraft; file: File; report: SourceModelGeometry }

/** Source files are candidates only; registered assets still come from the platform's versioned API. */
export const sourceModels: readonly SourceModel[] = [
  { id: 'electric-fastback', name: '电动快背轿车', kind: 'vehicle', url: '/models/concept-sedan/concept-sedan.glb', fileName: 'electric-fastback.glb',
    bytes: 3637804, sha256: 'd7dae8863d0b6fc4fd42a6201b19f86cb67f3e3497fbe385d602396941939929', author: 'vinish.dev',
    origin: 'https://vinish.dev/free-3d-models/realistic-cars', license: 'CC BY 4.0', licenseReference: 'https://creativecommons.org/licenses/by/4.0/',
    attribution: '“Electric Fastback” by vinish.dev (https://vinish.dev/free-3d-models/), CC BY 4.0', changes: '保留上游 GLB 原始字节；本预览不改材质、几何或缩放。', noticeUrl: '/models/concept-sedan/SOURCE.md' },
  { id: 'rocketbox-adult', name: '写实成人行人', kind: 'pedestrian', url: '/models/source-catalog/rocketbox-adult/rocketbox-male-adult-01.glb', fileName: 'rocketbox-male-adult-01.glb',
    bytes: 29969512, sha256: '79ff428cb67ed6a1ab6dd831857bf7fcc334c5ce2e67f28f01d624183ce86089', author: 'Microsoft Rocketbox',
    origin: 'https://github.com/microsoft/Microsoft-Rocketbox/tree/0943055d', license: 'MIT', licenseReference: '/models/source-catalog/rocketbox-adult/LICENSE.md',
    attribution: 'Copyright (c) 2020 Microsoft. Rocketbox avatar library, MIT License.', changes: 'FBX 转为自包含 GLB，保留网格、80 骨骼和完整 2048² PNG 贴图；使用全质量原始 GLB，不作 JPEG 重压缩、减面或贴图缩放。此来源预览未接入行走控制或 CARLA。', noticeUrl: '/models/source-catalog/rocketbox-adult/source.json' },
  { id: 'aw-hil-traffic-light-design', name: '交通灯工程模型', kind: 'traffic-light', url: '/models/source-catalog/aw-hil-traffic-light-design/aw-hil-traffic-light-design.glb', fileName: 'aw-hil-traffic-light-design.glb',
    bytes: 1025272, sha256: '55f7bbe4b85c8df78d611bdd03ab6a5a6c5e088e91557f765ed784016e0465c2', author: 'AW-HIL 项目',
    origin: '/models/source-catalog/aw-hil-traffic-light-design/source.json', license: '项目原创设计', licenseReference: '/models/source-catalog/aw-hil-traffic-light-design/SOURCE-NOTICE.txt',
    attribution: 'AW-HIL 项目原创参数化建模；无第三方网格或纹理。', changes: 'Blender 4.5.18 制作支柱、底座、螺栓、灯壳、遮阳罩及三片透镜；尺寸为工程设计，非实测。三色灯面均未点亮，未接入控制器或 CARLA。', noticeUrl: '/models/source-catalog/aw-hil-traffic-light-design/source.json' },
]

export async function loadSourceModel(source: SourceModel, signal: AbortSignal) {
  signal = AbortSignal.any([signal, AbortSignal.timeout(20_000)])
  const response = await fetch(source.url, { signal, credentials: 'same-origin', redirect: 'error' })
  if (!response.ok) throw new AssetFailure(`来源模型读取失败（${response.status}），请核对已发布的原件`)
  if (!response.body) throw new AssetFailure('来源模型响应为空')
  const reader = response.body.getReader(), chunks: Uint8Array[] = []; let size = 0
  try {
    for (;;) {
      const { done, value } = await reader.read(); if (done) break
      size += value.length
      if (size > MAX_ASSET_BYTES || size > source.bytes) throw new AssetFailure('来源模型长度超出锁定范围')
      chunks.push(value)
    }
  } catch (error) { await reader.cancel().catch(() => {}); throw error } finally { reader.releaseLock() }
  signal.throwIfAborted()
  const bytes = new Uint8Array(size); let offset = 0
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length }
  if (size !== source.bytes || await byteSha256(bytes) !== source.sha256) throw new AssetFailure('来源模型长度或 SHA-256 不一致，已阻止预览和登记')
  inspectGlb(bytes)
  const model = await parseAssetModel(bytes)
  try {
    signal.throwIfAborted(); model.updateMatrixWorld(true)
    model.traverse(node => { if ((node as THREE.SkinnedMesh).isSkinnedMesh) (node as THREE.SkinnedMesh).skeleton.update() })
    const box = new THREE.Box3().setFromObject(model, true), span = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3())
    if (box.isEmpty() || ![...box.min.toArray(), ...box.max.toArray()].every(Number.isFinite) || [span.x, span.y, span.z].some(v => v <= 0)) throw new AssetFailure('来源模型未解析出有效三维包围盒')
    let meshCount = 0; model.traverse(node => { if ((node as THREE.Mesh).isMesh) meshCount++ })
    // Same axis projection as the existing composer: ENU (x,y,z) -> glTF (x,z,-y).
    const report: SourceModelGeometry = { min: { x: box.min.x, y: box.min.y, z: box.min.z }, max: { x: box.max.x, y: box.max.y, z: box.max.z },
      editorAxisSize: { x: span.x, y: span.z, z: span.y }, editorAxisCenter: { x: center.x, y: -center.z, z: center.y }, meshCount }
    return { bytes, report }
  } finally { disposeAssetModel(model) }
}

export function sourceModelCandidate(source: SourceModel, bytes: Uint8Array, report: SourceModelGeometry): SourceModelCandidate {
  const dimensions = (): PendingDimensions => ({ lengthM: null, widthM: null, heightM: null })
  const document: SourceModelDraft = { schemaVersion: 'aw-hil.actor-asset/1', assetId: '', version: 1, name: `${source.name}（建模候选）`, kind: source.kind, blueprintId: '',
    dimensions: dimensions(), collision: { shape: '', dimensions: dimensions(), center: { x: null, y: null, z: null }, meshSha256: null }, physics: [],
    license: { name: source.license, reference: `${source.attribution} ${source.licenseReference}${source.additionalTerms ? '；标识限制 ' + source.additionalTerms.url : ''}；${source.changes}` },
    source: { fileName: source.fileName, sha256: source.sha256, origin: source.origin } }
  return { source, document, file: new File([bytes], source.fileName, { type: 'model/gltf-binary' }), report }
}
