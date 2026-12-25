import { describe, expect, it, vi } from 'vitest'
import { hasRoadDrag, readRoadDrag, ROAD_DRAG_MIME, writeRoadDrag } from './roadDragTransfer'

const sha = 'a'.repeat(64)
function transfer(raw = '', types = [ROAD_DRAG_MIME]) {
  return { types, getData: vi.fn(() => raw), setData: vi.fn(), effectAllowed: 'uninitialized' } as unknown as DataTransfer
}

describe('saved road drag reference', () => {
  it('writes only the versioned digest reference and a copy effect', () => {
    const data = transfer()
    writeRoadDrag(data, sha)
    expect(data.setData).toHaveBeenCalledExactlyOnceWith(ROAD_DRAG_MIME,
      JSON.stringify({ schemaVersion: 'aw-hil.road-drag/1', sha256: sha }))
    expect(data.effectAllowed).toBe('copy')
    for (const invalid of ['', 'A'.repeat(64), 'a'.repeat(63), 'https://example.invalid/road']) {
      expect(() => writeRoadDrag(data, invalid)).toThrow('摘要无效')
    }
    expect(data.setData).toHaveBeenCalledOnce()
  })

  it('checks protected dragover types without reading their data', () => {
    const data = transfer()
    vi.mocked(data.getData).mockImplementation(() => { throw new Error('protected') })
    expect(hasRoadDrag(data)).toBe(true)
    expect(data.getData).not.toHaveBeenCalled()
    expect(hasRoadDrag(transfer('', ['text/uri-list']))).toBe(false)
    expect(hasRoadDrag(null as unknown as DataTransfer)).toBe(false)
  })

  it('reads both member orders and whitespace but never fetches a URL', () => {
    const raw = JSON.stringify({ schemaVersion: 'aw-hil.road-drag/1', sha256: sha })
    expect(readRoadDrag(transfer(raw))).toBe(sha)
    expect(readRoadDrag(transfer(` { "sha256" : "${sha}", "schemaVersion" : "aw-hil.road-drag/1" } `))).toBe(sha)
    const other = transfer(raw, ['text/uri-list'])
    expect(readRoadDrag(other)).toBeNull()
    expect(other.getData).not.toHaveBeenCalled()
    expect(readRoadDrag(transfer(raw, [ROAD_DRAG_MIME, ROAD_DRAG_MIME]))).toBeNull()
  })

  it.each([
    '', 'https://example.invalid/road.xodr', 'not-json', 'null', '[]',
    JSON.stringify({ schemaVersion: 'aw-hil.road-drag/2', sha256: sha }),
    JSON.stringify({ schemaVersion: 'aw-hil.road-drag/1', sha256: sha, url: '/roads/a' }),
    JSON.stringify({ schemaVersion: 'aw-hil.road-drag/1', sha256: [sha] }),
    JSON.stringify({ schemaVersion: 'aw-hil.road-drag/1', sha256: 'A'.repeat(64) }),
    `{"schemaVersion":"aw-hil.road-drag/1","sha256":"${sha}","sha256":"${'b'.repeat(64)}"}`,
    `{"schemaVersion":"aw-hil.road-drag/1","sha256":"${sha}","\\u0073ha256":"${sha}"}`,
    ' '.repeat(513),
  ])('rejects invalid, extra, duplicate or oversized payload %s', raw => {
    expect(readRoadDrag(transfer(raw))).toBeNull()
  })

  it('contains browser access failures without creating a reference', () => {
    const data = transfer()
    vi.mocked(data.getData).mockImplementation(() => { throw new Error('unavailable') })
    expect(readRoadDrag(data)).toBeNull()
    expect(readRoadDrag(null as unknown as DataTransfer)).toBeNull()
  })
})
