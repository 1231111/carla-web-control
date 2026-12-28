import { describe, expect, it, vi } from 'vitest'
import * as T from 'three'
import { ActorLayer, changeRoute, roadLayer, transformPoses, type ViewActor } from './sceneViewport'
import { preparePrototype, SceneAssetCache, type ScenePrototype } from './sceneAssetCache'
import { asset, pending } from './sceneViewport.fixture'
import type { RoadPreviewData } from './roads'

function actor(id: string, x = 0): ViewActor {
  const { assetId, version, kind, blueprintId } = asset()
  return { id, assetId, assetVersion: version, kind, blueprintId, role: 'static', pose: { x, y: 0, z: 0, yawDeg: 0 }, route: [] }
}

function camera() {
  const camera = new T.PerspectiveCamera(50, 1, .05, 100)
  camera.position.set(0, 0, 8)
  camera.lookAt(0, 0, 0)
  camera.updateMatrixWorld()
  return camera
}

function boxModel() {
  const root = new T.Group()
  const texture = new T.Texture(), material = new T.MeshStandardMaterial({ map: texture, emissiveMap: texture })
  const box = new T.BoxGeometry(1,1,2)
  root.add(new T.Mesh(box, material))
  const second = new T.Mesh(box, material)
  second.position.set(0, 0, .25)
  root.add(second)
  return { proto: preparePrototype(root), onDispose: [texture, material, box].map(v => vi.spyOn(v, 'dispose')) }
}

it('原生演员只渲染可拾取朝向标记，不请求GLB；移动和资源释放仍按entity ID', () => {
  const load = vi.fn(async () => new Uint8Array()), parse = vi.fn(async () => boxModel().proto), notify = vi.fn()
  const pool = new SceneAssetCache({ load, parse, dispose: model => model.dispose() })
  const layer = new ActorLayer(() => {}, notify, pool)
  const native: ViewActor = { ...actor('native-pose'), assetId: 'carla-native-' + 'a'.repeat(64), assetVersion: 1, assetDigest: 'a'.repeat(64), blueprintId: 'vehicle.native.fixture', role: 'ego' }
  layer.replace([native], [], ['native-pose'])
  expect(load).not.toHaveBeenCalled(); expect(parse).not.toHaveBeenCalled(); expect(layer.assetCount).toBe(0)
  expect(layer.size).toBe(1); expect(layer.root.children).toHaveLength(1)
  expect(layer.pick(new T.Raycaster(new T.Vector3(.2, 5, -.03), new T.Vector3(0, -1, 0)))).toBe('native-pose')
  const marker = layer.root.children[0] as T.InstancedMesh
  const geometryDispose = vi.spyOn(marker.geometry, 'dispose'), materialDispose = vi.spyOn(marker.material as T.Material, 'dispose')
  layer.preview([{ id: 'native-pose', pose: { x: 10, y: 0, z: 0, yawDeg: 90 } }])
  expect(layer.bounds(['native-pose']).min.x).toBeGreaterThan(9)
  layer.replace([], [], [])
  expect(layer.size).toBe(0); expect(layer.root.children).toHaveLength(0)
  expect(geometryDispose).toHaveBeenCalledOnce(); expect(materialDispose).toHaveBeenCalledOnce()
  expect(notify).not.toHaveBeenCalledWith(expect.stringContaining('缺少'))
  layer.dispose()
})

describe('场景实例与视锥', () => {
  it('百个对象共享两组实例，逐对象剔除，宽相与三角形拾取一致', async () => {
    const { proto, onDispose } = boxModel(), loaded = pending<void>()
    const load = vi.fn(async () => new Uint8Array()), parse = vi.fn(async () => proto), notify = vi.fn()
    const pool = new SceneAssetCache({ load, parse, dispose: value => value.dispose() })
    const layer: ActorLayer = new ActorLayer(() => { if (layer.size) loaded.resolve() }, notify, pool)
    const actors = Array.from({ length: 100 }, (_, i) => actor(String(i), i * 10))
    layer.replace(actors, [asset()])
    await loaded.promise
    expect(layer.size).toBe(100)
    expect(layer.assetCount).toBe(1)
    expect(layer.root.children).toHaveLength(2)
    expect(load).toHaveBeenCalledOnce()
    expect(parse).toHaveBeenCalledOnce()
    const cam = camera(), ray = new T.Raycaster()
    layer.cull(cam)
    expect(layer.visibleCount).toBe(1)
    expect(layer.meshInstances).toBe(2)
    const draws = layer.root.children.map(node => {
      expect(node).toBeInstanceOf(T.InstancedMesh)
      return node as T.InstancedMesh
    })
    const release = draws.map(item => vi.spyOn(item, 'dispose'))
    expect(draws.every(item => item.count === 1)).toBe(true)
    const matrix = new T.Matrix4()
    draws[1].getMatrixAt(0, matrix)
    expect(new T.Vector3().setFromMatrixPosition(matrix).x).toBeCloseTo(.25)
    ray.setFromCamera(new T.Vector2(0,0), cam)
    expect(layer.pick(ray)).toBe('0')
    expect(layer.inBox(cam,new T.Vector2(-1,-1),new T.Vector2(1,1))).toEqual(['0'])
    layer.preview([{ id: '0', pose: { x: 1000, y: 4, z: 2, yawDeg: 90 } }])
    layer.cull(cam)
    expect(layer.visibleCount).toBe(0)
    expect(layer.pick(ray)).toBeUndefined()
    expect(layer.bounds(['0']).getCenter(new T.Vector3()).toArray()).toEqual([1000,2,-4.125])
    layer.replace(actors.slice(0,2), [asset()])
    layer.cull(cam)
    expect(layer.pick(ray)).toBe('0')
    expect(parse).toHaveBeenCalledOnce()
    onDispose.forEach(spy => expect(spy).not.toHaveBeenCalled())
    layer.replace([], [])
    layer.dispose()
    layer.dispose()
    layer.replace(actors, [asset()])
    expect(layer.root.children).toHaveLength(0)
    expect(layer.size).toBe(0)
    expect(notify).not.toHaveBeenCalled()
    ;[...release, ...onDispose].forEach(spy => expect(spy).toHaveBeenCalledOnce())
  })

  it('迟到解析不会把已删除对象或旧代次写回', async () => {
    const started = pending<void>(), finish = pending<ScenePrototype>(), disposed = pending<void>(), notify = vi.fn()
    const { proto, onDispose } = boxModel()
    const pool = new SceneAssetCache({
      load: async () => new Uint8Array(),
      parse: async () => { started.resolve(); return finish.promise },
      dispose: model => { model.dispose(); disposed.resolve() },
    })
    const layer = new ActorLayer(vi.fn(), notify, pool)
    layer.replace([actor('one')], [asset()])
    await started.promise
    layer.replace([], [])
    finish.resolve(proto)
    await disposed.promise
    expect(layer.size).toBe(0)
    expect(layer.assetCount).toBe(0)
    expect(layer.root.children).toHaveLength(0)
    expect(notify).not.toHaveBeenCalled()
    onDispose.forEach(spy => expect(spy).toHaveBeenCalledOnce())
    layer.dispose()
  })

  it('同一待载入版本只更新当前坐标，无须重载，异常后重试不复用失败项', async () => {
    const failed = pending<string>(), ready = pending<void>(), started = pending<void>(), finish = pending<ScenePrototype>()
    const parse = vi.fn(async () => { started.resolve(); return finish.promise }).mockRejectedValueOnce(new Error('解析失败'))
    const pool = new SceneAssetCache({ load: async () => new Uint8Array(), parse, dispose: model => model.dispose() })
    const layer: ActorLayer = new ActorLayer(() => { if (layer.size) ready.resolve() }, m => failed.resolve(m), pool)
    layer.replace([actor('first')], [asset()])
    expect(await failed.promise).toContain('解析失败')
    expect(layer.pendingCount).toBe(0)
    expect(layer.root.children).toHaveLength(0)
    layer.replace([actor('retry')], [asset()])
    await started.promise
    layer.replace([actor('updated', 30)], [asset()])
    finish.resolve(boxModel().proto)
    await ready.promise
    expect(layer.size).toBe(1)
    expect(layer.bounds(['retry']).isEmpty()).toBe(true)
    expect(layer.bounds(['updated']).min.x).toBeCloseTo(29)
    expect(parse).toHaveBeenCalledTimes(2)
    layer.dispose()
  })

  it('错误蓝图、模糊版本与无坐标声明拒绝下载，不替换成默认模型', () => {
    const load = vi.fn(async () => new Uint8Array()), error = vi.fn()
    const pool = new SceneAssetCache({ load, parse: async () => boxModel().proto, dispose: p => p.dispose() })
    const layer = new ActorLayer(vi.fn(), error, pool)
    layer.replace([actor('wrong')], [{...asset(), blueprintId: 'other'}])
    expect(error).toHaveBeenCalledWith(expect.stringContaining('蓝图'))
    layer.replace([actor('missing')], [{...asset(), frameDeclaration: undefined}])
    expect(error).toHaveBeenCalledWith(expect.stringContaining('坐标'))
    layer.replace([actor('ambiguous')], [asset(), asset()])
    expect(error).toHaveBeenLastCalledWith(expect.stringContaining('唯一'))
    expect(load).not.toHaveBeenCalled()
    expect(layer.assetCount).toBe(0)
    layer.dispose()
  })
})

describe('道路和临时手势', () => {
  it('保留 OpenDRIVE 米制坐标和标线，拒绝失配采样', () => {
    const road: RoadPreviewData = { signals: [], roads: [{
      id: 'road-1', name: '测试道路', junctionId: '-1', lengthM: 12, centerline: [[4,5], [16,5]],
      lanes: [{ id: -1, type: 'driving', widthM: 4, marking: 'broken', centerline: [[4,3], [16,3]],
        leftEdge: [[4,5],[16,5]], rightEdge: [[4,1],[16,1]] }],
    }] }
    const textures = { asphalt: new T.Texture(), normal: new T.Texture(), concrete: new T.Texture() }
    const group = roadLayer(road, textures)
    expect(group.children).toHaveLength(3)
    const [lane, first] = group.children as T.Mesh[]
    expect(lane.geometry.getAttribute('position').count).toBe(6)
    expect(first.geometry.getAttribute('position').count).toBe(12)
    expect(new T.Box3().setFromObject(group).min.z).toBe(-5)
    road.roads[0].lanes[0].centerline.pop()
    expect(() => roadLayer(road, textures)).toThrow('采样')
  })

  it('移动或旋转均从按下时快照计算，保留高度与多选相对位置', () => {
    const start = [actor('A'), actor('B',5)].map(({ id, pose }) => ({ id, pose: { ...pose, z: 1.5, yawDeg: 179 } }))
    const moved = transformPoses(start,1,-4,0)
    expect(moved.map(item => item.pose.x)).toEqual([1,6])
    expect(moved[0].pose).toEqual({ x:1, y:-4, z:1.5, yawDeg:179 })
    expect(transformPoses(start,0,0,2)[1].pose).toEqual({ x:5, y:0, z:1.5, yawDeg:-179 })
    expect(start[0].pose).toEqual({ x:0, y:0, z:1.5, yawDeg:179 })
  })

  it('增改删路线点独立生成副本且拒绝陈旧索引', () => {
    const a = { ...actor('A'), route: [{ x:1,y:2,z:3 }] }
    const point = { x:4,y:5,z:6 }
    expect(changeRoute(a, -1, point).route).toEqual([...a.route, point])
    expect(changeRoute(a, 0, point).route).toEqual([point])
    expect(changeRoute(a, 0).route).toEqual([])
    expect(() => changeRoute(a, 9, point)).toThrow('不存在')
    expect(a.route).toEqual([{ x:1,y:2,z:3 }])
  })
})
