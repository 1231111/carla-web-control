import { describe, expect, it, vi } from 'vitest'
import { ACTOR_DRAG_MIME, hasActorDrag, readActorDrag, writeActorDrag, type ActorDragReference } from './actorDragTransfer'

const value: ActorDragReference = { assetId: 'asset-vehicle:one', version: 2, role: 'traffic', sourceSha256: 'a'.repeat(64) }
const payload = JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value })
function transfer(raw = payload, types = [ACTOR_DRAG_MIME]) {
  return { types, getData: vi.fn(() => raw), setData: vi.fn(), effectAllowed: 'uninitialized' } as unknown as DataTransfer
}

describe('exact actor asset drag reference', () => {
  it('writes only a precise identity, role and original digest with a copy effect', () => {
    const data = transfer()
    writeActorDrag(data, value)
    expect(data.setData).toHaveBeenCalledExactlyOnceWith(ACTOR_DRAG_MIME, payload)
    expect(data.effectAllowed).toBe('copy')
    expect(readActorDrag(transfer())).toEqual(value)
    for (const role of ['ego', 'traffic', 'static'] as const) expect(readActorDrag(transfer(JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, role })))).toEqual({ ...value, role })
  })

  it('reads reordered fields and bounded whitespace, including maximum identity and version', () => {
    const reference = { ...value, assetId: 'a'.repeat(128), version: Number.MAX_SAFE_INTEGER }
    expect(readActorDrag(transfer(` { "role":"traffic", "sourceSha256":"${reference.sourceSha256}", "assetId":"${reference.assetId}", "version":${reference.version}, "schemaVersion":"aw-hil.actor-drag/1" } `))).toEqual(reference)
  })

  it('inspects dragover formats without reading browser-protected data', () => {
    const data = transfer()
    vi.mocked(data.getData).mockImplementation(() => { throw new Error('protected') })
    expect(hasActorDrag(data)).toBe(true)
    expect(data.getData).not.toHaveBeenCalled()
    expect(hasActorDrag(transfer('', ['text/uri-list']))).toBe(false)
    expect(hasActorDrag(null as unknown as DataTransfer)).toBe(false)
  })

  it.each([
    '', 'https://example.invalid/model.glb', 'null', '[]', 'not-json',
    JSON.stringify({ ...value }), JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/2', ...value }),
    JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, url: '/asset/model.glb' }),
    JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, blueprintId: 'vehicle.sample' }),
    JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, assetId: '../asset' }),
    JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, assetId: 'a'.repeat(129) }),
    JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, version: 0 }),
    JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, version: -1 }),
    JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, version: 1.5 }),
    JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, version: Number.MAX_SAFE_INTEGER + 1 }),
    JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, version: '2' }),
    JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, role: 'admin' }),
    JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, sourceSha256: 'A'.repeat(64) }),
    JSON.stringify({ schemaVersion: 'aw-hil.actor-drag/1', ...value, sourceSha256: 'a'.repeat(63) }),
    payload.replace('"version":2', '"version":2,"version":3'),
    payload.replace('"assetId":', '"assetId":"other","assetId":'),
    payload.replace('"assetId":', '"\\u0061ssetId":'),
    ' '.repeat(1025),
  ])('rejects invalid, extra, duplicate or oversized drag data %s', raw => {
    expect(readActorDrag(transfer(raw))).toBeNull()
  })

  it('refuses invalid sender data and duplicate/foreign formats without reading it', () => {
    const data = transfer()
    for (const invalid of [{ ...value, version: 0 }, { ...value, role: ['traffic'] }, { ...value, geometry: {} }, null]) {
      expect(() => writeActorDrag(data, invalid as ActorDragReference)).toThrow('无效')
    }
    expect(data.setData).not.toHaveBeenCalled()
    const foreign = transfer(payload, ['text/plain'])
    expect(readActorDrag(foreign)).toBeNull(); expect(foreign.getData).not.toHaveBeenCalled()
    expect(readActorDrag(transfer(payload, [ACTOR_DRAG_MIME, ACTOR_DRAG_MIME]))).toBeNull()
    expect(readActorDrag(null as unknown as DataTransfer)).toBeNull()
  })
})
