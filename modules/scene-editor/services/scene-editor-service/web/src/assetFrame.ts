import { MathUtils, Matrix4, Vector3 } from 'three'
import { validateFrameDeclaration, type ActorAssetRecord, type AssetFrameBasis } from './assetTypes'

import type { ScenePoint, ScenePose } from './sceneDocument'

const ENU_TO_THREE = new Matrix4().set(
  1, 0, 0, 0,
  0, 0, 1, 0,
  0, -1, 0, 0,
  0, 0, 0, 1,
)
export function toThree({ x, y, z }: ScenePoint) { return new Vector3(x, z, -y) }
export function fromThree(p: Vector3): ScenePoint { return { x: p.x, y: -p.z, z: p.y } }

/** A reviewed orthonormal basis maps native points to forward, left, up. */
function toActor(basis: AssetFrameBasis): Matrix4 {
  const { forward, left, up, origin } = basis
  return new Matrix4().makeBasis(new Vector3(...forward), new Vector3(...left), new Vector3(...up))
    .transpose().multiply(new Matrix4().makeTranslation(-origin[0], -origin[1], -origin[2]))
}

export function assetFrame(asset: ActorAssetRecord) {
  if ('placementReady' in asset && asset.placementReady !== true) {
    const detail = 'frameError' in asset && typeof asset.frameError === 'string' ? asset.frameError : ''
    throw new Error(detail || '平台尚未确认当前资产版本可用于摆放')
  }
  const frame = validateFrameDeclaration(asset.frameDeclaration, asset.source.sha256)
  const bundle = asset.productionBundle
  if (frame.source.method === 'blender-profile' || bundle) {
    const modeling = bundle?.contract === 'aw-hil.modeling/1'
    const boundReference = bundle && (modeling
      ? frame.source.method === 'manual-review' && frame.source.reference.startsWith('sha256:' + bundle.sha256 + '#manifest.json;review:')
        && /^[a-f0-9]{64}$/.test(frame.source.reference.slice(('sha256:' + bundle.sha256 + '#manifest.json;review:').length))
      : frame.source.method === 'blender-profile' && frame.source.reference === 'sha256:' + bundle.sha256 + '#report.json')
    if (!boundReference || bundle?.available !== true ||
        bundle.previewSha256 !== asset.source.sha256 || frame.source.evidenceSha256 !== bundle.sha256)
      throw new Error('资产坐标声明未绑定当前版本的制作包')
  }
  const collisionOffset = toActor(frame.collision)
  return {
    glb: toActor(frame.glb),
    collision: collisionOffset,
    collisionCenter: new Vector3().copy(asset.collision.center).applyMatrix4(collisionOffset),
  }
}

/** ENU yaw is counter-clockwise from east. Native GLB and collision are independent. */
export function actorWorld(pose: ScenePose, target = new Matrix4()): Matrix4 {
  if (![pose.x, pose.y, pose.z, pose.yawDeg].every(Number.isFinite)) throw new Error('对象位姿不是有限数值')
  return target.makeRotationZ(MathUtils.degToRad(pose.yawDeg)).premultiply(ENU_TO_THREE).setPosition(toThree(pose))
}

export function signedYaw(degrees: number): number {
  return ((degrees + 180) % 360 + 360) % 360 - 180
}
