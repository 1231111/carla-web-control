/** Independently re-read an exact profile before applying one reversible actor edit. */
import { bindNativeActorDynamics, type ComposerState, type SceneActor } from './sceneComposer'
import { readVehicleDynamics, type DynamicsProfileRef } from './vehicleDynamics'

export async function applyNativeActorDynamics(state: ComposerState, id: string, reference: DynamicsProfileRef | undefined,
  patch: Partial<SceneActor>, signal: AbortSignal, canApply: () => boolean = () => true) {
  const revision = state.revision
  const session = JSON.stringify([state.session.mode, state.session.scenarioId, state.session.versionId, state.session.baseSha256])
  const profile = reference ? await readVehicleDynamics(reference, signal) : undefined
  // A late read cannot overwrite a newer local edit, closed dialog or changed session.
  if (signal.aborted || state.revision !== revision || session !== JSON.stringify([state.session.mode, state.session.scenarioId, state.session.versionId, state.session.baseSha256]) || !canApply()) throw new Error('对象或场景状态已变化，动力学未应用；请重新打开并核对')
  bindNativeActorDynamics(state, id, profile, patch)
}
