import { describe, expect, it } from 'vitest'
import { consumeRoadForComposer, MAX_ROAD_TRANSFER_BYTES, MAX_ROAD_TRANSFER_AGE_MS, roadDigest, roadPlacement, storeRoadForComposer, verifyRoadArtifact } from './toolRoadTransfer'
import type { RoadArtifact } from './roads'

function memory() {
  const entries = new Map<string, string>()
  return { entries, getItem: (key: string) => entries.get(key) ?? null,
    setItem: (key: string, value: string) => { entries.set(key, value) }, removeItem: (key: string) => { entries.delete(key) } }
}
async function artifact(): Promise<RoadArtifact> {
  const xodr = '<OpenDRIVE><road id="verified-offline-fixture" /></OpenDRIVE>'
  const digest = await roadDigest(new TextEncoder().encode(xodr))
  return { xodr, sha256: digest, engineVerified: false, storageVerified: false,
    road: { schemaVersion: 'aw-hil.road-reference/1', source: 'opendrive', sourceFileId: digest,
      fileSha256: digest, roadMu: .8, segments: [] },
    validation: { passed: true, sha256: digest, checks: [{ name: 'offline-fixture', passed: true }], roads: 1, lengthM: 20, junctions: 0, connections: 0 },
    preview: { roads: [{ id: '0', name: '测试路段', junctionId: '-1', lengthM: 20,
      centerline: [[0, 0], [20, 0]], lanes: [{ id: -1, type: 'driving', widthM: 3.5, marking: 'solid',
        centerline: [[0, -1.75], [20, -1.75]], leftEdge: [[0, 0], [20, 0]], rightEdge: [[0, -3.5], [20, -3.5]] }] }], signals: [] } }
}

describe('roadgen 到编排画布的临时道路交接', () => {
  it('逐字节核对原件并只消费一次，未登记预览不会变成已登记道路', async () => {
    const input = await artifact(), storage = memory()
    await storeRoadForComposer(input, storage)
    const result = await consumeRoadForComposer(storage)
    expect(result).toEqual(input)
    expect(result?.storageVerified).toBe(false)
    expect(await consumeRoadForComposer(storage)).toBeNull()
  })
  it('拒绝篡改原件、引用摘要、失败校验和非有限预览坐标', async () => {
    const input = await artifact()
    for (const bad of [
      { ...input, xodr: input.xodr + ' ' },
      { ...input, road: { ...input.road, sourceFileId: 'b'.repeat(64) } },
      { ...input, validation: { ...input.validation, passed: false } },
      { ...input, preview: { ...input.preview, roads: [{ ...input.preview.roads[0], centerline: [[NaN, 0], [1, 0]] }] } },
    ]) await expect(verifyRoadArtifact(bad)).rejects.toThrow()
  })
  it('损坏或超限交接不会留下可再次读取的会话条目', async () => {
    const storage = memory(), input = await artifact()
    await storeRoadForComposer(input, storage)
    const key = [...storage.entries.keys()][0]
    storage.setItem(key, 'invalid json')
    await expect(consumeRoadForComposer(storage)).rejects.toThrow('损坏')
    expect(storage.entries.size).toBe(0)
    await expect(storeRoadForComposer({ ...input, xodr: 'x'.repeat(MAX_ROAD_TRANSFER_BYTES) }, storage)).rejects.toThrow('上限')
  })
  it('初始位置与朝向来自真实机动车道采样', async () => {
    const input = await artifact()
    expect(roadPlacement(input.preview)).toEqual({ x: 0, y: -1.75, z: 0, yawDeg: 0 })
    expect(roadPlacement(null)).toBeNull()
  })
  it('过期、未来及缺少时间的旧会话均一次清除，不能在后续入口复活', async () => {
    const input = await artifact(), storage = memory(), createdAt = 1000
    for (const now of [createdAt - 1, createdAt + MAX_ROAD_TRANSFER_AGE_MS + 1]) {
      await storeRoadForComposer(input, storage, createdAt)
      await expect(consumeRoadForComposer(storage, now)).rejects.toThrow('过期或时间无效')
      expect(storage.entries.size).toBe(0)
    }
    await storeRoadForComposer(input, storage, createdAt)
    const key = [...storage.entries.keys()][0], legacy = JSON.parse(storage.getItem(key)!)
    delete legacy.createdAt; storage.setItem(key, JSON.stringify(legacy))
    await expect(consumeRoadForComposer(storage, createdAt)).rejects.toThrow('过期或时间无效')
    expect(storage.entries.size).toBe(0)
  })
})
