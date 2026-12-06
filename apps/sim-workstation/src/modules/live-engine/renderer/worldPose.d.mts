export interface ScenePose {
  position: [number, number, number]
  // Columns are the scene's x/right, y/up and z/back axes.
  basis: [number[], number[], number[]]
}
export function threePose(ego: any): ScenePose | null
export function relativeTransform(anchor: any, now: any): ScenePose | null
export function interpolatePose(a: any, b: any, f: number): any | null
export function samplePose(samples: { t: number; ego: any }[], t: number): any | null
