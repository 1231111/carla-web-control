import { describe, expect, it } from 'vitest'
import { addParticipant, defaultScene, removeParticipant,
  toPipelineScenario, toRoadGenerate, toScenarioCreate } from './canvasModel'
describe('canvasModel', () => {
  it('ego cannot be removed, traffic can', () => {
    const s = defaultScene()
    expect(removeParticipant(s, 'ego')).toBe(false)
    expect(removeParticipant(s, 'npc-1')).toBe(true)
  })
  it('pipeline payload carries pose in radians', () => {
    const s = defaultScene(); s.participants[0].yawDeg = 90
    const p = toPipelineScenario(s)
    expect(p.participants[0].pose.yaw).toBeCloseTo(Math.PI / 2)
    expect(p.map.mapId).toBe('Town03')
  })
  it('scenario create snapshot splits ego and traffic', () => {
    const s = defaultScene(); addParticipant(s)
    const body = toScenarioCreate(s, '2026-12-18T00:00:00Z')
    expect(body.snapshot.egoVehicle.id).toBe('ego')
    expect(body.snapshot.traffic).toHaveLength(2)
    expect(body.snapshot.metadata.source).toBe('scene-editor-canvas')
  })
  it('road template payload and mu flow into snapshot', () => {
    const s = defaultScene()
    s.road.template = 'cross'; s.road.roadMu = 0.3; s.roadMu = 0.3
    const payload = toRoadGenerate(s)
    expect(payload.template).toBe('cross')
    expect(payload.params.roadMu).toBe(0.3)
    const body = toScenarioCreate(s, '2026-12-21T00:00:00Z')
    expect(body.snapshot.environment.roadFriction).toBe(0.3)
  })
})
