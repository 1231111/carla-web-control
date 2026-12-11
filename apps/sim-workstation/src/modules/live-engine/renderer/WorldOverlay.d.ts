import type * as THREE from 'three'

export interface OverlayCounts {
  surfaces: number
  markings: number
  crosswalks: number
  directionArrows: number
  trafficLights: number
  actors: number
}

export class WorldOverlay {
  constructor(scene?: THREE.Scene)
  root: THREE.Group
  road: THREE.Group
  actors: THREE.Group
  counts: OverlayCounts
  actorObjects: Map<string, THREE.Group>
  signalActorIds: Set<string>
  ego: any
  disposed: boolean
  attach(scene: THREE.Scene): this
  setRoad(data: any): void
  setEgo(ego: any): void
  setActors(actors: any[], ego?: any): void
  setVisible(on: boolean): void
  dispose(): void
}
