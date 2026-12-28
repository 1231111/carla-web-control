import { describe, expect, it } from 'vitest'
import { normalizeSceneScript } from './sceneScript'

function source() {
  return { schemaVersion: 'aw-hil.scene-script/1', template: 'overtaking', stopLines: [], events: [], evaluations: [{
    id: 'overtake', metric: 'overtaking-time', actorId: 'ego', targetId: 'npc', comparison: 'at-most', threshold: 20, required: true,
    overtaking: { triggerDistanceM: 25, earliestLaneChangeS: 2, targetLane: { roadId: '7', laneId: -2 }, maxAccelerationMps2: 3, completionGapM: 8 },
  }] }
}

describe('明确冻结完成超越后回原车道', () => {
  it('旧目标不补默认字段，显式新目标精确保留', () => {
    const before = source()
    expect(normalizeSceneScript(before)).toEqual(before)
    Object.assign(before.evaluations[0]!.overtaking, { returnToOriginLane: true })
    expect(normalizeSceneScript(before)).toEqual(before)
  })
  it('不把字符串或数值当作完成回道要求', () => {
    for (const value of [1, 'true', [], {}]) {
      const changed = source()
      Object.assign(changed.evaluations[0]!.overtaking, { returnToOriginLane: value })
      expect(() => normalizeSceneScript(changed)).toThrow()
    }
  })
})
