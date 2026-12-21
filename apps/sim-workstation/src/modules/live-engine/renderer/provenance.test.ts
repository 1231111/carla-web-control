import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createHash } from 'node:crypto'
import { describe, expect, it } from 'vitest'

const repo = resolve(process.cwd(), '../..')
const checksum = (path: string) => createHash('sha256').update(readFileSync(path)).digest('hex')

// Fixed hash baseline (stage-1 refactor): the legacy React `frontend/` copy was
// removed; these hashes pin the migrated renderer/model bytes so any drift is
// an explicit, reviewed change instead of a silent divergence.
const RENDERER_BASELINE: Record<string, string> = {
  'LidarScene.js': '5d088dde5a284ddc5936f6f7ac09231ddad587a302ad8885c38694899a6a2cfb',
  'WorldOverlay.js': 'b97e0520e9b39ebb101f200c3ba076a14eaa4526910810077a8da184d929dc40',
  'pointCloud.mjs': '02ff8649c89e3f2f838179c1ae1615ce8d03c3a61a7e3578b0da97e291f8d3b2',
  'worldOverlay.mjs': 'cacd903d820e5cd8906d70d1bbd3c52d19191a129182b7a6f127301abdda875c',
}
const MODEL_BASELINE: Record<string, string> = {
  'ego-research-suv.glb': 'b12610667f9ee1b6b5095df8bf5845c315507948a7a80018a6009bf46090ab5b',
  'source.json': '429f3ba0102266c15b0de52eeb0303d36a47f42c4ae84b17a10171b18274f59d',
  'LICENSE': 'c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4',
  'NOTICE': '8d6d9f18973b74868556db1aa911961a75a11d85f4c9c131f1e2f19bf5b17985',
}

describe('native LiDAR renderer and model provenance', () => {
  it('keeps the existing point transforms/colors, fine-point shaders, truth geometry and lifecycle implementation', () => {
    for (const [file, hash] of Object.entries(RENDERER_BASELINE)) {
      expect(checksum(resolve(repo, 'apps/sim-workstation/src/modules/live-engine/renderer', file))).toBe(hash)
    }
  })
  it('keeps the actual licensed 3D SUV bytes, source metadata and license notices without substituting a photograph', () => {
    const output = resolve(repo, 'apps/sim-workstation/public/models/research-suv')
    for (const [file, hash] of Object.entries(MODEL_BASELINE)) {
      expect(checksum(resolve(output, file))).toBe(hash)
    }
    const provenance = JSON.parse(readFileSync(resolve(output, 'source.json'), 'utf8'))
    expect(checksum(resolve(output, 'ego-research-suv.glb'))).toBe(provenance.convertedSha256)
    expect(provenance.convertedSha256).toBe('b12610667f9ee1b6b5095df8bf5845c315507948a7a80018a6009bf46090ab5b')
    expect(provenance.sourceTriangles).toBe(143748)
    expect(provenance.totalTriangles).toBe(149712)
    expect(provenance.meshCount).toBe(21)
  })
})
