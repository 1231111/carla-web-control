import { Vector3 } from 'three'
import { describe, expect, it } from 'vitest'
import { actorWorld, assetFrame, fromThree, signedYaw, toThree } from './assetFrame'
import { asset } from './sceneViewport.fixture'

describe('模型、碰撞与 ENU 的独立坐标链', () => {
  it.each([[0, 1, 0], [90, 0, 1], [180, -1, 0], [270, 0, -1], [-90, 0, -1]])(
    '航向 %i° 的车头、左手和上轴', (yawDeg, dx, dy) => {
      const pose = { x: 23, y: -31, z: 2, yawDeg }
      const frame = assetFrame(asset()), world = actorWorld(pose)
      const p = (x: number, y: number, z: number) => fromThree(new Vector3(x,y,z).applyMatrix4(frame.glb).applyMatrix4(world))
      expect(p(0,0,0)).toEqual({ x: 23, y: -31, z: 2 })
      expect(p(0,0,1)).toEqual({ x: 23 + dx, y: -31 + dy, z: 2 })
      expect(p(1,0,0)).toEqual({ x: 23 - dy, y: -31 + dx, z: 2 })
      expect(p(0,1,0)).toEqual({ x: 23, y: -31, z: 3 })
      expect(fromThree(frame.collisionCenter.applyMatrix4(world))).toEqual({ x: 23 + 2 * dx, y: -31 + 2 * dy, z: 3 })
    })

  it('不按名字、尺寸或几何中心推断原点与朝向', () => {
    const row = asset()
    row.frameDeclaration!.glb = { forward: [-1,0,0], up: [0,0,1], left: [0,-1,0], origin: [2,5,1] }
    row.frameDeclaration!.collision.origin = [4,1,-1]
    const { glb, collisionCenter } = assetFrame(row)
    expect(new Vector3(1,3,4).applyMatrix4(glb).toArray()).toEqual([1,2,3])
    expect(collisionCenter.toArray()).toEqual([3,-4,2])
    const p = { x: -2, y: 5, z: -1 }
    expect(fromThree(toThree(p))).toEqual(p)
    expect(signedYaw(-540)).toBe(-180)
    expect(signedYaw(450)).toBe(90)
    expect(() => actorWorld({ ...p, yawDeg: Infinity })).toThrow('有限')
  })

  it('缺失、左手、非正交或陈旧声明不会创建模型', () => {
    const row = asset()
    expect(() => assetFrame({ ...row, frameDeclaration: undefined })).toThrow('坐标')
    row.frameDeclaration!.glb.left = [-1,0,0]
    expect(() => assetFrame(row)).toThrow('正交')
    row.frameDeclaration!.glb = asset().frameDeclaration!.glb
    row.frameDeclaration!.collision.forward = [0,-1,1]
    expect(() => assetFrame(row)).toThrow('正交')
    row.source.sha256 = 'a'.repeat(64)
    expect(() => assetFrame(row)).toThrow('摘要')
  })

  it('GLB 可用但独立摆放准入失败时保留平台原因', () => {
    const rejected = { ...asset(), placementReady: false, frameError: '版本证据与声明不符' }
    expect(() => assetFrame(rejected)).toThrow('版本证据与声明不符')
  })

  it('制作包的来源、报告和预览原件必须属于同一版本', () => {
    const row = asset(), digest = 'f'.repeat(64)
    row.frameDeclaration!.source = { method: 'blender-profile', reference: 'sha256:' + digest + '#report.json', evidenceSha256: digest }
    expect(() => assetFrame(row)).toThrow('制作包')
    row.productionBundle = {
      sha256: digest, previewSha256: row.source.sha256, manifestSha256: digest, fbxSha256: digest,
      profileSha256: digest, sourceSha256: digest, available: true, bytes: 1, url: '/test', availabilityError: null,
    }
    expect(assetFrame(row).glb.determinant()).toBeCloseTo(1)
    row.productionBundle.available = false
    expect(() => assetFrame(row)).toThrow('制作包')
    row.productionBundle.available = true
    row.productionBundle.previewSha256 = digest
    expect(() => assetFrame(row)).toThrow('制作包')
    row.productionBundle.previewSha256 = row.source.sha256
    row.frameDeclaration!.source.reference = 'different'
    expect(() => assetFrame(row)).toThrow('制作包')
    row.frameDeclaration!.source = { method: 'manual-review', reference: 'test' }
    expect(() => assetFrame(row)).toThrow('制作包')
  })
  it('已验证建模子契约严格绑定签核清单，不放宽既有制作包规则', () => {
    const row = asset(), digest = 'f'.repeat(64), review = 'e'.repeat(64)
    row.productionBundle = { contract: 'aw-hil.modeling/1', sha256: digest, previewSha256: row.source.sha256, manifestSha256: digest, fbxSha256: digest,
      profileSha256: digest, sourceSha256: digest, available: true, bytes: 1, url: '/test', availabilityError: null }
    row.frameDeclaration!.source = { method: 'manual-review', reference: `sha256:${digest}#manifest.json;review:${review}`, evidenceSha256: digest }
    expect(assetFrame(row).glb.determinant()).toBeCloseTo(1)
    delete row.productionBundle.contract; expect(() => assetFrame(row)).toThrow('制作包')
    row.productionBundle.contract = 'aw-hil.modeling/1'
    row.frameDeclaration!.source.evidenceSha256 = 'a'.repeat(64); expect(() => assetFrame(row)).toThrow('制作包')
    row.frameDeclaration!.source.evidenceSha256 = digest
    row.frameDeclaration!.source.reference += 'extra'; expect(() => assetFrame(row)).toThrow('制作包')
    row.frameDeclaration!.source.reference = `sha256:${'a'.repeat(64)}#manifest.json;review:${review}`; expect(() => assetFrame(row)).toThrow('制作包')
    row.frameDeclaration!.source.reference = `sha256:${digest}#manifest.json;review:${review}`
    row.frameDeclaration!.source.method = 'blender-profile'; expect(() => assetFrame(row)).toThrow('制作包')
  })
})
