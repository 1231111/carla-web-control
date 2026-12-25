import type { ActorAssetRecord } from './assetTypes'

export function asset(): ActorAssetRecord {
  const dimensions = { lengthM: 2, widthM: 1, heightM: 1 }
  const sha256 = 'd'.repeat(64)
  return {
    schemaVersion: 'aw-hil.actor-asset/1', assetId: 'test:model', version: 3, status: 'active', available: true,
    kind: 'obstacle', blueprintId: 'static.test', name: '测试样本', dimensions, physics: [],
    license: { name: 'test', reference: 'test' }, source: { fileName: 'unit.glb', origin: 'test', sha256 },
    collision: { shape: 'box', dimensions, center: { x: 0, y: -2, z: 1 } },
    frameDeclaration: {
      schemaVersion: 'aw-hil.actor-frame/1', unit: 'm', handedness: 'right', engineVerified: false, glbSha256: sha256,
      glb: { forward: [0, 0, 1], left: [1, 0, 0], up: [0, 1, 0], origin: [0, 0, 0] },
      collision: { forward: [0, -1, 0], left: [1, 0, 0], up: [0, 0, 1], origin: [0, 0, 0] },
      source: { method: 'manual-review', reference: 'unit test' },
    },
  }
}

export function pending<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(done => { resolve = done })
  return { promise, resolve }
}
