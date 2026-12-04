import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createHash } from 'node:crypto'
import { describe, expect, it } from 'vitest'

const repo = resolve(process.cwd(), '../..')
const checksum = (path: string) => createHash('sha256').update(readFileSync(path)).digest('hex')
describe('native LiDAR renderer and model provenance', () => {
  it('keeps the existing point transforms/colors, fine-point shaders, truth geometry and lifecycle implementation', () => {
    for (const file of ['LidarScene.js', 'WorldOverlay.js', 'pointCloud.mjs', 'worldOverlay.mjs']) {
      expect(checksum(resolve(repo, 'apps/sim-workstation/src/modules/live-engine/renderer', file)))
        .toBe(checksum(resolve(repo, 'frontend/src/modules/simulation/lidar', file)))
    }
  })
  it('copies the actual licensed 3D SUV bytes, source metadata and license notices without substituting a photograph', () => {
    const output = resolve(repo, 'apps/sim-workstation/public/models/research-suv')
    for (const file of ['ego-research-suv.glb', 'source.json', 'LICENSE', 'NOTICE']) {
      expect(checksum(resolve(output, file))).toBe(checksum(resolve(repo, 'frontend/public/models/research-suv', file)))
    }
    const provenance = JSON.parse(readFileSync(resolve(output, 'source.json'), 'utf8'))
    expect(checksum(resolve(output, 'ego-research-suv.glb'))).toBe(provenance.convertedSha256)
    expect(provenance.convertedSha256).toBe('b12610667f9ee1b6b5095df8bf5845c315507948a7a80018a6009bf46090ab5b')
    expect(provenance.sourceTriangles).toBe(143748)
    expect(provenance.totalTriangles).toBe(149712)
    expect(provenance.meshCount).toBe(21)
  })
})
