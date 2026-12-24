import type { ActorAssetRecord } from './assetTypes'
import type { RoadPreviewData, XY } from './roads'
import { cloneSceneValue, type SceneActor, type ScenePoint } from './sceneDocument'
import { scriptEvaluationRefs, type SceneScript, type ScriptLane, type ScriptTemplate } from './sceneScript'

export interface ScriptAssetChoices { ego: ActorAssetRecord; vehicle?: ActorAssetRecord; person?: ActorAssetRecord; signal?: ActorAssetRecord }
/** Build positions and routes from independently loaded road geometry; never invent a road or asset. */
export function buildScriptTemplate(template: ScriptTemplate, road: RoadPreviewData, choices: ScriptAssetChoices, duration: number) {
  if (duration < 30) throw new Error('首批剧本需要至少30秒；请先调整场景时长')
  const rawLanes = road.roads.flatMap(r => r.lanes.filter(l => l.type === 'driving' && l.centerline.length >= 2).map(l => ({
    ref: { roadId: r.id, laneId: l.id } as ScriptLane, width: l.widthM,
    junctionId: r.junctionId,
    points: (l.id > 0 ? [...l.centerline].reverse() : [...l.centerline]) as XY[],
  })))
  const length = (points: XY[]) => points.slice(1).reduce((n, p, i) => n + Math.hypot(p[0] - points[i]![0], p[1] - points[i]![1]), 0)
  const heading = (a: XY, b: XY) => Math.atan2(b[1] - a[1], b[0] - a[0])
  const angleDiff = (a: number, b: number) => Math.abs(Math.atan2(Math.sin(a-b), Math.cos(a-b)))
  const lanes = rawLanes.map(start => {
    const points = [...start.points], used = new Set([start]), initialHeading = heading(points[0]!, points[1]!)
    let junctionEntryM: number | undefined
    for (let depth = 0; depth < 4; depth++) {
      const last = points.at(-1)!, candidates = rawLanes.filter(next => !used.has(next) && Math.hypot(next.points[0]![0] - last[0], next.points[0]![1] - last[1]) < .05 && angleDiff(initialHeading, heading(next.points.at(-2)!, next.points.at(-1)!)) < .1)
      if (candidates.length !== 1) break
      const next = candidates[0]!
      if (next.junctionId !== '-1' && junctionEntryM === undefined) junctionEntryM = length(points)
      used.add(next); points.push(...next.points.slice(1))
    }
    return { ...start, points, junctionEntryM }
  })
  // Both paths must physically intersect, and enough approach remains for a stop.
  function crossing(a: XY[], b: XY[]) {
    let station = 0, work = 0
    for (let i = 1; i < a.length; i++) {
      const p = a[i-1]!, q = a[i]!, dx = q[0]-p[0], dy = q[1]-p[1], segment = Math.hypot(dx,dy)
      for (let j = 1; j < b.length; j++) {
        if (++work > 1_000_000) throw new Error('路网交点检查超过预算，请选择较小路网或自定义剧本')
        const r = b[j-1]!, s = b[j]!, ex = s[0]-r[0], ey = s[1]-r[1], det = dx*ey-dy*ex
        if (Math.abs(det) < 1e-8 || Math.abs((dx*ex+dy*ey)/(segment*Math.hypot(ex,ey))) > .3) continue
        const t = ((r[0]-p[0])*ey-(r[1]-p[1])*ex)/det, u = ((r[0]-p[0])*dy-(r[1]-p[1])*dx)/det
        if (t >= 0 && t <= 1 && u >= 0 && u <= 1 && station+t*segment > 40) return station+t*segment
      }
      station += segment
    }
    return undefined
  }
  let redCross: typeof lanes[number] | undefined, intersectionM: number | undefined
  const lane = lanes.find(l => {
    if (length(l.points) < (template === 'overtaking' ? 100 : 45)) return false
    if (template !== 'red-light-stop') return true
    for (const candidate of lanes) {
      if (candidate.ref.roadId === l.ref.roadId) continue
      const at = crossing(l.points,candidate.points)
      if (at !== undefined && at < length(l.points)-5) { redCross=candidate; intersectionM=at; return true }
    }
    return false
  })
  if (!lane) throw new Error(template === 'red-light-stop' ? '真实道路缺少有足够接近距离且实际相交的横向车道；请制作路口道路' : '真实道路缺少足够长的行驶车道；超车需至少100米，其余需45米')
  const sample = (points: XY[], distance: number) => {
    let remaining = distance
    for (let i = 1; i < points.length; i++) {
      const a = points[i - 1]!, b = points[i]!, segment = Math.hypot(b[0] - a[0], b[1] - a[1])
      if (!segment) continue
      if (remaining <= segment) return { x: a[0] + (b[0] - a[0]) * remaining / segment, y: a[1] + (b[1] - a[1]) * remaining / segment, z: 0, yawDeg: Math.atan2(b[1] - a[1], b[0] - a[0]) * 180 / Math.PI }
      remaining -= segment
    }
    throw new Error('路线采样超过真实道路长度')
  }
  const point = (p: ScenePoint) => ({ x: p.x, y: p.y, z: p.z })
  const makeActor = (id: string, name: string, role: SceneActor['role'], asset: ActorAssetRecord | undefined, distance: number, speed: number, points = lane.points): SceneActor => {
    if (!asset || !asset.available || !asset.frameDeclaration || asset.placementReady === false || asset.status === 'retired') throw new Error(name + '尚未选择原件和坐标可用的精确资产版本')
    const pose = sample(points, distance)
    return { id, name, role, kind: asset.kind, assetId: asset.assetId, assetVersion: asset.version, assetDigest: asset.source.sha256, blueprintId: asset.blueprintId,
      ...(asset.dynamicsProfile ? { dynamicsProfile: cloneSceneValue(asset.dynamicsProfile) } : {}), pose, speedMps: speed,
      route: role === 'traffic' ? [point(pose), ...Array.from({ length: 9 }, (_, i) => point(sample(points, distance + (length(points) - distance - .1) * (i + 1) / 9)))] : [], behaviors: [], evaluationRefs: [] }
  }
  if (choices.ego.kind !== 'vehicle' || choices.vehicle && choices.vehicle.kind !== 'vehicle' || choices.person && choices.person.kind !== 'pedestrian' || choices.signal && choices.signal.kind !== 'traffic-light') throw new Error('资产类型与剧本角色不符')
  const ego = makeActor('ego', '被测车 · 算法控制', 'ego', choices.ego, 8, template === 'red-light-stop' ? 13.9 : 12)
  const actors = [ego], script: SceneScript = { schemaVersion: 'aw-hil.scene-script/1', template, stopLines: [], events: [], evaluations: [
    { id: 'no-collision', actorId: ego.id, metric: 'collision-count', comparison: 'at-most', threshold: 0, required: true },
    { id: 'deceleration', actorId: ego.id, metric: 'maximum-deceleration', comparison: 'at-most', threshold: 8, required: true },
  ] }
  if (template === 'overtaking' || template === 'cut-in') {
    const adjacent = lanes.find(l => l.ref.roadId === lane.ref.roadId && Math.sign(l.ref.laneId) === Math.sign(lane.ref.laneId) && Math.abs(l.ref.laneId - lane.ref.laneId) === 1)
    if (!adjacent) throw new Error('超车/加塞模板需要真实道路上的同向相邻车道；请制作双车道道路')
    const car = makeActor('lead', template === 'overtaking' ? '前车' : '加塞车辆', 'traffic', choices.vehicle, template === 'overtaking' ? 38 : 28, 6, template === 'overtaking' ? lane.points : adjacent.points)
    actors.push(car)
    script.events.push({ id: 'lead-route', name: '参与车沿路线行驶', actorId: car.id, trigger: { type: 'time', value: 0, comparison: 'at-least' }, action: { type: 'follow-route', speedMps: 6, accelerationMps2: 2 }, durationS: duration })
    script.evaluations.push({ id: 'safe-gap', actorId: ego.id, targetId: car.id, metric: 'minimum-gap', comparison: 'at-least', threshold: 2, required: true })
    if (template === 'overtaking') script.evaluations.push({ id: 'complete-overtake', actorId: ego.id, targetId: car.id, metric: 'overtaking-time', comparison: 'at-most', threshold: duration - 5, required: true,
      overtaking: { triggerDistanceM: 25, earliestLaneChangeS: 2, targetLane: adjacent.ref, maxAccelerationMps2: 3, completionGapM: 8 } })
    else script.events.push({ id: 'cut-in', name: '接近后确定性加塞', actorId: car.id, trigger: { type: 'distance', actorId: car.id, targetId: ego.id, value: 15, comparison: 'at-most' }, action: { type: 'change-lane', targetLane: lane.ref, speedMps: 8, accelerationMps2: 2 }, durationS: 3 })
  }
  if (template === 'red-light-stop') {
    if (!redCross || intersectionM === undefined) throw new Error('红灯急停模板需真实相交的横向车道；请制作路口道路')
    const stopStation = lane.junctionEntryM !== undefined ? lane.junctionEntryM - 2 : intersectionM - 3
    const signal = makeActor('signal', '主车进口信号灯', 'static', choices.signal, stopStation, 0), linePose = sample(lane.points, stopStation), angle = linePose.yawDeg * Math.PI / 180
    signal.pose.x += -Math.sin(angle) * (lane.width / 2 + 1); signal.pose.y += Math.cos(angle) * (lane.width / 2 + 1)
    signal.pose.yawDeg = ((linePose.yawDeg + 360) % 360) - 180
    actors.push(signal)
    script.stopLines.push({ id: 'stop-line', name: '主车进口停止线', signalActorId: signal.id, approachYawDeg: linePose.yawDeg,
      start: { x: linePose.x - Math.sin(angle) * lane.width / 2, y: linePose.y + Math.cos(angle) * lane.width / 2, z: 0 },
      end: { x: linePose.x + Math.sin(angle) * lane.width / 2, y: linePose.y - Math.cos(angle) * lane.width / 2, z: 0 } })
    script.events.push({ id: 'green', name: '初始绿灯', actorId: signal.id, trigger: { type: 'time', value: 0, comparison: 'at-least' }, action: { type: 'signal-state', signalState: 'green' }, durationS: .05 },
      { id: 'red', name: '接近停止线切红', actorId: signal.id, trigger: { type: 'distance-to-line', actorId: ego.id, stopLineId: 'stop-line', value: 25, comparison: 'at-most' }, action: { type: 'signal-state', signalState: 'red' }, durationS: .05 })
    const car = makeActor('cross-car', '横向来车', 'traffic', choices.vehicle, 3, 0, redCross.points); actors.push(car)
    script.events.push({ id: 'cross-traffic', name: '红灯后横向车驶入', actorId: car.id, trigger: { type: 'after-event', eventId: 'red', value: 2, comparison: 'at-least' }, action: { type: 'follow-route', speedMps: 8, accelerationMps2: 2 }, durationS: 15 })
    script.evaluations.push({ id: 'no-red-crossing', actorId: ego.id, stopLineId: 'stop-line', metric: 'red-light-violations', comparison: 'at-most', threshold: 0, required: true },
      { id: 'stopped', actorId: ego.id, stopLineId: 'stop-line', metric: 'stop-before-line', comparison: 'at-most', threshold: 5, required: true },
      { id: 'safe-gap', actorId: ego.id, targetId: car.id, metric: 'minimum-gap', comparison: 'at-least', threshold: 2, required: true })
  }
  if (template === 'pedestrian-crossing') {
    const p = sample(lane.points, 35), yaw = p.yawDeg * Math.PI / 180, person = makeActor('walker', '横穿行人', 'traffic', choices.person, 35, 0)
    person.pose = { x: p.x - Math.sin(yaw) * 5, y: p.y + Math.cos(yaw) * 5, z: 0, yawDeg: p.yawDeg > 90 ? p.yawDeg - 270 : p.yawDeg + 90 }
    person.route = [point(person.pose), { x: p.x + Math.sin(yaw) * 5, y: p.y - Math.cos(yaw) * 5, z: 0 }]
    person.pose.yawDeg = Math.atan2(person.route[1]!.y - person.pose.y, person.route[1]!.x - person.pose.x) * 180 / Math.PI
    actors.push(person)
    script.events.push({ id: 'cross', name: '主车接近触发行人横穿', actorId: person.id, trigger: { type: 'distance', actorId: ego.id, targetId: person.id, value: 25, comparison: 'at-most' }, action: { type: 'follow-route', speedMps: 1.4, accelerationMps2: 1 }, durationS: 10 })
    script.evaluations.push({ id: 'safe-gap', actorId: ego.id, targetId: person.id, metric: 'minimum-gap', comparison: 'at-least', threshold: 2, required: true })
  }
  for (const actor of actors) actor.evaluationRefs = scriptEvaluationRefs(script, actor.id)
  return { actors, script, assets: [...new Map(Object.values(choices).filter((a): a is ActorAssetRecord => !!a).map(a => [`${a.assetId}@${a.version}`, a])).values()] }
}
