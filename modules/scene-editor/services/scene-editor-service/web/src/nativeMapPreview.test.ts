import { afterEach, expect, it, vi } from 'vitest'
import * as T from 'three'
import { checkedNativeMapPreview, loadNativeMapPreview, nativeRoadLayer } from './nativeMapPreview'

const reference = { sourceSha256: 'a'.repeat(64), worldId: '42', mapName: 'Carla/Maps/fixture', opendriveSha256: 'b'.repeat(64) }
const receipt = () => ({ contractVersion: 'aw-hil.native-map-preview/1', ...reference, coordinateSystem: 'ENU',
  sampleDistanceM: 2, engineVerified: false, productionAccepted: false, lanes: [{ roadId: '7', sectionId: 0,
    laneId: -1, laneType: 'driving', marking: { left: ['Solid', 'Solid'], right: ['Broken', 'Broken'] },
    leftEdge: [[1, 2, 3], [5, 2, 4]], rightEdge: [[1, 0, 3], [5, 0, 4]], centerline: [[1, 1, 3], [5, 1, 4]] }] })
afterEach(() => vi.unstubAllGlobals())

it('native preview binds exact source/world/map/hash and rejects missing or malformed geometry', () => {
  expect(checkedNativeMapPreview(receipt(), reference).lanes).toHaveLength(1)
  for (const key of ['sourceSha256', 'worldId', 'mapName', 'opendriveSha256'] as const) {
    expect(() => checkedNativeMapPreview({ ...receipt(), [key]: 'changed' }, reference)).toThrow()
  }
  for (const change of [{ productionAccepted: true }, { engineVerified: true }, { coordinateSystem: 'CARLA' },
    { lanes: [] }, { lanes: [...receipt().lanes, ...receipt().lanes] }]) {
    expect(() => checkedNativeMapPreview({ ...receipt(), ...change }, reference)).toThrow()
  }
  const malformed = receipt(); malformed.lanes[0]!.leftEdge[0]![2] = Number.NaN
  expect(() => checkedNativeMapPreview(malformed, reference)).toThrow()
  const truncated = receipt(); truncated.lanes[0]!.marking.left.pop()
  expect(() => checkedNativeMapPreview(truncated, reference)).toThrow()
})

it('native mesh preserves measured ENU elevation and does not flatten or substitute roads', () => {
  const root = nativeRoadLayer(checkedNativeMapPreview(receipt(), reference))
  const mesh = root.children[0] as T.Mesh<T.BufferGeometry, T.Material>
  const points = mesh.geometry.getAttribute('position')
  expect([points.getX(0), points.getY(0), points.getZ(0)]).toEqual([1, 3, -2])
  expect(new T.Box3().setFromObject(root).max.y).toBe(4)
  expect(root.children).toHaveLength(1)
  mesh.geometry.dispose(); mesh.material.dispose()
})

it('single-point native lanes remain valid data without inventing a second point or surface', () => {
  const value = receipt(), singleton = structuredClone(value.lanes[0]!)
  singleton.laneId = -2
  for (const points of [singleton.centerline, singleton.leftEdge, singleton.rightEdge, singleton.marking.left, singleton.marking.right]) points.pop()
  value.lanes.push(singleton)
  const checked = checkedNativeMapPreview(value, reference), group = nativeRoadLayer(checked)
  expect(checked.lanes).toHaveLength(2); expect(group.children).toHaveLength(1)
  const mesh = group.children[0] as T.Mesh<T.BufferGeometry, T.Material>
  mesh.geometry.dispose(); mesh.material.dispose()
  expect(() => nativeRoadLayer({ ...checked, lanes: [checked.lanes[1]!] })).toThrow('未补造几何')
})

it('native map loader performs bounded authenticated editor read and rejects an error receipt', async () => {
  const fetch = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => new Response(JSON.stringify({ code: 0, data: receipt() }), { headers: { 'content-type': 'application/json' } }))
  vi.stubGlobal('fetch', fetch)
  await expect(loadNativeMapPreview(reference)).resolves.toMatchObject({ worldId: '42' })
  expect(fetch.mock.calls[0]?.[0]).toBe('/api/v1/scene-editor/roads/native-map-geometry')
  fetch.mockImplementationOnce(async () => new Response(JSON.stringify({ code: 503, message: '原生地图不可读', data: null }), { status: 503, headers: { 'content-type': 'application/json' } }))
  await expect(loadNativeMapPreview(reference)).rejects.toThrow('原生地图不可读')
})
