// Self-developed canvas model (B route). Pure functions, unit-tested.
// Canvas coordinates are world metres; the snapshot shape matches the
// platform SceneSnapshot contract (egoVehicle + traffic participants).
export interface CanvasParticipant {
  id: string; name: string; role: 'ego' | 'traffic'
  x: number; y: number; yawDeg: number; speedMps: number
}
export type RoadTemplateId = 'straight' | 'curve' | 'cross'
export interface CanvasRoad {
  template: RoadTemplateId; lengthM: number; radiusM: number
  approachLengthM: number; laneWidthM: number; lanesPerDirection: number
  roadMu: number
}
export interface CanvasScene {
  name: string; mapId: string; weather: string; durationS: number
  roadMu: number; road: CanvasRoad
  participants: CanvasParticipant[]
}
export const defaultRoad = (): CanvasRoad => ({
  template: 'straight', lengthM: 200, radiusM: 120, approachLengthM: 80,
  laneWidthM: 3.5, lanesPerDirection: 1, roadMu: 0.8 })
export const defaultScene = (): CanvasScene => ({
  name: '未命名场景', mapId: 'Town03', weather: 'clear', durationS: 60,
  roadMu: 0.8, road: defaultRoad(),
  participants: [
    { id: 'ego', name: '主车', role: 'ego', x: 0, y: 0, yawDeg: 0, speedMps: 0 },
    { id: 'npc-1', name: '社会车辆1', role: 'traffic', x: 30, y: 3.5, yawDeg: 0, speedMps: 8 },
  ],
})
let seq = 1
export function addParticipant(scene: CanvasScene): CanvasParticipant {
  const p: CanvasParticipant = { id: `npc-${Date.now()}-${seq++}`,
    name: `社会车辆${scene.participants.length}`, role: 'traffic',
    x: 15, y: -3.5, yawDeg: 0, speedMps: 8 }
  scene.participants.push(p); return p
}
export function removeParticipant(scene: CanvasScene, id: string): boolean {
  const p = scene.participants.find((i) => i.id === id)
  if (!p || p.role === 'ego') return false  // ego is mandatory
  scene.participants = scene.participants.filter((i) => i.id !== id)
  return true
}
const rad = (deg: number) => (deg * Math.PI) / 180
/** Payload for POST /api/v1/scene-pipeline/export-xosc (inline scenario). */
export function toPipelineScenario(scene: CanvasScene) {
  return { name: scene.name, map: { mapId: scene.mapId },
    environment: { weather: scene.weather }, durationS: scene.durationS,
    participants: scene.participants.map((p) => ({
      id: p.id, name: p.id,
      pose: { x: p.x, y: p.y, z: 0, yaw: rad(p.yawDeg) },
      speedMps: p.speedMps })) }
}
/** Payload for POST /api/v1/scenarios (platform SceneSnapshot contract). */
export function toScenarioCreate(scene: CanvasScene, nowIso: string) {
  const ego = scene.participants.find((p) => p.role === 'ego')!
  const entity = (p: CanvasParticipant) => ({
    id: p.id, name: p.name, model: 'vehicle.tesla.model3',
    pose: { x: p.x, y: p.y, z: 0, yaw: rad(p.yawDeg) },
    speedMps: p.speedMps, behavior: 'cruise', routeId: null })
  return { name: scene.name, category: 'urban', tags: ['canvas-editor'],
    map: { mapId: scene.mapId }, environment: { weather: scene.weather },
    snapshot: { schemaVersion: '1.0', sceneId: 'canvas-draft',
      map: { mapId: scene.mapId, name: scene.mapId },
      egoVehicle: { ...entity(ego), role: 'ego', dynamics: {} },
      traffic: scene.participants.filter((p) => p.role !== 'ego')
        .map((p) => ({ ...entity(p), kind: 'vehicle' })),
      sensors: [], environment: { weather: scene.weather, roadFriction: scene.roadMu },
      obstacles: [], routes: [], events: [],
      metadata: { name: scene.name, description: '自研画布编辑',
        tags: ['canvas-editor'], createdBy: 'user', createdAt: nowIso,
        source: 'scene-editor-canvas' } } }
}

/** Payload for POST /api/v1/scene-pipeline/generate-road. */
export function toRoadGenerate(scene: CanvasScene) {
  const r = scene.road
  return { template: r.template, format: 'summary', params: {
    lengthM: r.lengthM, radiusM: r.radiusM, approachLengthM: r.approachLengthM,
    laneWidthM: r.laneWidthM, lanesPerDirection: r.lanesPerDirection,
    roadMu: r.roadMu } }
}
