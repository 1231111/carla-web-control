/** A handoff is an editing intent only. Its preview/material never becomes authoritative. */
import { consumeRoadForComposer, discardRoadForComposer, type SessionStore } from './toolRoadTransfer'
import { loadSavedRoad, type BoundSceneRoad } from './sceneRoadBinding'
import { setRoad, type ComposerState } from './sceneComposer'

type RoadLoader = typeof loadSavedRoad
export interface ComposerRoadTransfer {
  sha256: string; binding: BoundSceneRoad; context: string
  hadRoad: boolean; actorCount: number; hadUnsavedChanges: boolean
}
function context(state: ComposerState) {
  return JSON.stringify([state.revision, state.session.mode, state.session.scenarioId, state.session.versionId])
}
function unchanged(state: ComposerState, expected: string) {
  if (context(state) !== expected) throw new Error('当前场景在道路核验期间已变化，未替换道路；请从道路制作页重新交接')
}
function editable(state: ComposerState) {
  if (state.session.readOnly || state.session.mode === 'migration') throw new Error('当前档案为只读或待解析状态，未替换道路；请先完成显式解析或另存')
}
function browserStorage() { return typeof sessionStorage === 'undefined' ? undefined : sessionStorage }
export async function prepareComposerRoadTransfer(state: ComposerState, options: {
  incomingScene: boolean; storage?: SessionStore; signal?: AbortSignal; now?: number; load?: RoadLoader
}): Promise<ComposerRoadTransfer | null> {
  const storage = options.storage ?? browserStorage()
  if (!storage) return null
  // Explicit scene identities have precedence, even if their subsequent read fails.
  if (options.incomingScene) { discardRoadForComposer(storage); return null }
  const expected = context(state), artifact = await consumeRoadForComposer(storage, options.now)
  if (!artifact) return null
  editable(state)
  if (!artifact.storageVerified) throw new Error('交接道路尚未保存到主平台，请先在道路制作页保存原件，再用于场景编排')
  const binding = await (options.load ?? loadSavedRoad)(artifact.sha256, options.signal)
  options.signal?.throwIfAborted(); unchanged(state, expected)
  if (binding.road.source !== 'opendrive' || binding.road.fileSha256 !== artifact.sha256) throw new Error('主平台道路读回身份与交接摘要不一致，未替换道路')
  return { sha256: artifact.sha256, binding, context: expected, hadRoad: state.road !== null,
    actorCount: state.actors.length, hadUnsavedChanges: state.session.dirty }
}
/** Only an explicit confirmation invokes this operation; setRoad is one reversible command. */
export async function applyComposerRoadTransfer(state: ComposerState, offer: ComposerRoadTransfer,
  signal?: AbortSignal, load: RoadLoader = loadSavedRoad): Promise<BoundSceneRoad> {
  editable(state); unchanged(state, offer.context)
  const binding = await load(offer.sha256, signal)
  signal?.throwIfAborted(); editable(state); unchanged(state, offer.context)
  if (binding.road.source !== 'opendrive' || binding.road.fileSha256 !== offer.sha256) throw new Error('确认时主平台道路身份不一致，未替换道路')
  setRoad(state, binding.road)
  return binding
}
