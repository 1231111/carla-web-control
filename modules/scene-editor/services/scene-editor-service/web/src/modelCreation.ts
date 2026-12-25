import { AssetFailure, type ActorAssetDocument, type ActorKind } from './assetTypes'
import type { ModelType, ModelingSpecs } from './modeling'

export function modelCreationPath(kind: Extract<ActorKind, 'vehicle' | 'pedestrian' | 'traffic-light'>): string {
  return `/modeling?type=${kind === 'pedestrian' ? 'person' : kind}`
}

export function creationEntry(value: unknown, specs: ModelingSpecs): { type: ModelType; name: string } {
  const kind = value === undefined ? 'person' : value
  if (typeof kind !== 'string' || !Object.prototype.hasOwnProperty.call(specs.types, kind)) {
    throw new Error('新建模型类型无效，未自动选择其他类型')
  }
  const type = kind as ModelType
  return { type, name: `新建${specs.types[type].label}` }
}

/** Explicit user ownership selection, recorded against the exact uploaded source. */
export function selfAuthoredSource(source: ActorAssetDocument['source']): Pick<ActorAssetDocument, 'source' | 'license'> {
  if (!source.fileName || !/^[0-9a-f]{64}$/.test(source.sha256)) throw new AssetFailure('请先选择并核验自主制作的模型原件')
  return {
    source: { ...source, origin: `用户自主制作：${source.fileName}` },
    license: { name: 'user-authored', reference: `用户自主制作声明；原件 SHA-256：${source.sha256}` },
  }
}
