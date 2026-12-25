/** Browser-session operation journal. It records uncertain writes, never business records. */
import { reactive } from 'vue'
export type AuthoringWritePhase = 'idle' | 'pending' | 'unknown' | 'checking' | 'confirmed' | 'rejected' | 'blocked'
export interface AuthoringWriteState<T> { phase: AuthoringWritePhase; generation: number; target: T | null; detail: string }
export interface AuthoringOperation { pending: boolean; unknown: boolean }
const LIMIT = 64
export function createAuthoringWriteRegistry(limit = LIMIT) {
 if (!Number.isSafeInteger(limit) || limit < 1 || limit > LIMIT) throw new Error('未决登记容量须在 1–64 之间')
 const registry = new Map<string, AuthoringWriteState<unknown>>()
 const blocked: AuthoringWriteState<unknown> = Object.freeze({phase:'blocked',generation:0,target:null,detail:'本会话已有 64 项未决写入，当前操作未受理。请先只读核对已有目标；不会丢弃原未决记录或扩大容量。'})
 return function stateFor<T>(scope: string): AuthoringWriteState<T> {
  if (!scope.trim()) throw new Error('写事务需要明确身份')
  let state = registry.get(scope)
  if (!state) {
    if (registry.size >= limit) {
      const completed = [...registry].find(([, value]) => !['pending', 'unknown', 'checking'].includes(value.phase))
      if (!completed) return blocked as AuthoringWriteState<T>
      completed[1].phase='blocked';completed[1].target=null;completed[1].detail='原编辑句柄已回收，当前操作未受理。请关闭后重新打开，禁止使用过期编辑句柄写入。'
      registry.delete(completed[0])
    }
    state = reactive({ phase: 'idle' as AuthoringWritePhase, generation: 0, target: null, detail: '' }); registry.set(scope, state)
  }
  return state as AuthoringWriteState<T>
 }
}
export const authoringWriteState = createAuthoringWriteRegistry()
function copy<T>(value: T): T { return JSON.parse(JSON.stringify(value)) as T }
export function operationState(state: AuthoringWriteState<unknown>): AuthoringOperation {
  return { pending: state.phase === 'pending' || state.phase === 'checking', unknown: state.phase === 'unknown' || state.phase === 'checking' }
}
export function writeBlocked(state: AuthoringWriteState<unknown>) { return ['pending', 'unknown', 'checking','blocked'].includes(state.phase) }
export function beginAuthoringWrite<T>(state: AuthoringWriteState<T>, target: T) {
  if (writeBlocked(state)) throw new Error('已有写入待确认，请先只读核对，禁止重复提交')
  const frozen = copy(target)
  state.generation++; state.target = frozen; state.phase = 'pending'; state.detail = ''
  return state.generation
}
export function finishAuthoringWrite<T>(state: AuthoringWriteState<T>, generation: number, outcome: 'confirmed' | 'rejected' | 'unknown', detail = '') {
  if (state.generation !== generation || state.phase !== 'pending') return false
  state.phase = outcome; state.detail = detail; return true
}
export function interruptAuthoringWrite(state: AuthoringWriteState<unknown>) {
  if (state.phase === 'pending' || state.phase === 'checking') {
    state.generation++; state.phase = 'unknown'; state.detail = '编辑器已离开，写入结果尚未确认；请只读核对原目标，禁止重发'
  }
}
export function beginAuthoringCheck(state: AuthoringWriteState<unknown>) {
  if (state.phase !== 'unknown' || !state.target) throw new Error('没有需要核对的未决写入')
  state.generation++; state.phase = 'checking'; return state.generation
}
export function finishAuthoringCheck(state: AuthoringWriteState<unknown>, generation: number, confirmed: boolean, detail = '') {
  if (state.generation !== generation || state.phase !== 'checking') return false
  state.phase = confirmed ? 'confirmed' : 'unknown'; state.detail = detail; return confirmed
}
export function sameAuthoringValue(a: unknown, b: unknown): boolean {
  if (a === b) return true
  if (Array.isArray(a)) return Array.isArray(b) && a.length === b.length && a.every((value, index) => sameAuthoringValue(value, b[index]))
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(b)) return false
  const left = a as Record<string, unknown>, right = b as Record<string, unknown>
  return Object.keys(left).length === Object.keys(right).length && Object.keys(left).every(key => Object.prototype.hasOwnProperty.call(right, key) && sameAuthoringValue(left[key], right[key]))
}
