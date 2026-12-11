import type * as THREE from 'three'
import type { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import type { CloudData } from './pointCloud.mjs'

export class LidarScene {
  constructor(container: HTMLElement, onError?: (message: string) => void)
  renderer: THREE.WebGLRenderer
  scene: THREE.Scene
  camera: THREE.PerspectiveCamera
  controls: OrbitControls
  cloud: THREE.Points
  ego: THREE.Group
  egoVisual: THREE.Group
  overlay: {
    counts: { surfaces: number; markings: number; crosswalks: number; directionArrows: number; trafficLights: number; actors: number }
    setEgo(ego: any): void
  }
  disposed: boolean
  resetView(preset?: 'pointcloud' | 'top' | 'camera'): void
  setCameraGeometry(profile: any): void
  setCloud(cloud: CloudData): void
  setPointSize(value: number): void
  setEgoVisible(visible: boolean): void
  setRoad(data: any): void
  setActors(actors: any[], ego: any): void
  setAnchorPose(ego: any, t?: number): void
  setPoseSamples(samples: { t: number; ego: any }[], lag?: number): void
  setOverlayVisible(visible: boolean): void
  resize(): void
  dispose(): void
}
