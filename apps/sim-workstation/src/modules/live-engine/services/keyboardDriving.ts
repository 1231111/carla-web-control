import { computed, onBeforeUnmount, onMounted, ref, shallowReactive, shallowRef, watch, type Ref } from 'vue'
import { liveEngineApi, type KeyboardSource, type ManualControl } from './liveEngine'
import { readWheelDevice, readWheelInput, type WheelCalibration, type WheelDevice, type WheelInput } from './steeringWheel'

export interface CalibratedWheel { device: WheelDevice; calibration: WheelCalibration }
export interface ManualSteeringDisplay { input: 'keyboard' | 'wheel'; angle: number }

const controls = new Map([
  ['KeyW', 'forward'], ['ArrowUp', 'forward'], ['KeyS', 'reverse'], ['ArrowDown', 'reverse'],
  ['KeyA', 'left'], ['ArrowLeft', 'left'], ['KeyD', 'right'], ['ArrowRight', 'right'], ['Space', 'brake'],
])
const stop: ManualControl = { throttle: 0, steer: 0, brake: 1, reverse: false, hand_brake: false }

function editing(target: EventTarget | null) {
  return target instanceof HTMLElement &&
    (target.isContentEditable || target.closest('input, textarea, select, [role="textbox"], [role="combobox"]') !== null)
}

export function useManualDriving(source: Readonly<Ref<KeyboardSource | null>>, available: Readonly<Ref<boolean>>,
  onError: (message: string) => void, wheel: Readonly<Ref<CalibratedWheel | null>>) {
  const enabled = ref(false), stopping = ref(false)
  const confirmedSession = shallowRef<{ source: KeyboardSource; id: string } | null>(null)
  const wheelAngle = ref<number | null>(null), wheelReverse = ref(false), wheelPedalsIdle = ref(false)
  const keyboardDirection = ref(0)
  const steeringDisplay = computed<ManualSteeringDisplay | null>(() => {
    if (!enabled.value) return null
    if (!wheel.value) return { input: 'keyboard', angle: keyboardDirection.value * 180 }
    return wheelAngle.value === null ? null : { input: 'wheel', angle: wheelAngle.value }
  })
  const pressed = shallowReactive(new Set<string>())
  const pressedActions = computed(() => new Set([...pressed].map(key => controls.get(key))))
  let session: { source: KeyboardSource; id: string; seq: number } | null = null
  let timer: ReturnType<typeof setInterval> | undefined, wheelFrame: number | undefined
  let wheelInput: WheelInput | null = null, lastSent: ManualControl = stop, lastSentAt = 0
  let keyboardReverse = false
  let inFlight = false, pending = false, disposed = false

  function updateKeyboardDirection() {
    const keys = pressedActions.value
    keyboardDirection.value = Number(keys.has('right')) - Number(keys.has('left'))
  }

  function command() {
    if (!enabled.value) return stop
    if (wheel.value) return wheelInput?.control ?? stop
    const keys = pressedActions.value
    const forward = keys.has('forward'), reverse = keys.has('reverse')
    const steer = keyboardDirection.value * .45
    const braking = keys.has('brake') || (forward && reverse)
    const driving = !braking && forward !== reverse
    if (driving) keyboardReverse = reverse
    return { throttle: driving ? .25 : 0, steer, brake: braking ? 1 : 0,
      reverse: keyboardReverse, hand_brake: false }
  }

  async function send() {
    if (!session) return
    if (inFlight) { pending = true; return }
    inFlight = true; pending = false
    const active = session
    const release = !enabled.value
    const control = active.seq === 0 ? stop : command()
    lastSent = control
    lastSentAt = performance.now()
    try {
      await liveEngineApi.keyboardControl({ ...active.source, session_id: active.id,
        seq: ++active.seq, release, ...control })
      if (!disposed && !release && enabled.value && active.seq === 1) {
        confirmedSession.value = { source: active.source, id: active.id }
      }
    } catch (cause) {
      if (!disposed) onError(cause instanceof Error ? cause.message : String(cause))
      if (!release) disarm()
    } finally {
      if (release) { session = null; stopping.value = false }
      inFlight = false
      if (pending) void send()
    }
  }

  function disarm() {
    if (!enabled.value) return
    enabled.value = false; pressed.clear(); clearInterval(timer)
    keyboardDirection.value = 0
    keyboardReverse = false
    if (wheelFrame !== undefined) cancelAnimationFrame(wheelFrame)
    wheelFrame = undefined; wheelInput = null; wheelAngle.value = null
    wheelReverse.value = false; wheelPedalsIdle.value = false
    stopping.value = true
    void send()
  }

  function sampleWheel(binding: CalibratedWheel, reverse = false) {
    const device = readWheelDevice(binding.device)
    return device && readWheelInput(device, binding.calibration, reverse)
  }

  function watchWheel() {
    const binding = wheel.value
    if (!enabled.value || !binding) return
    const next = sampleWheel(binding, wheelReverse.value)
    if (!next) {
      onError('方向盘已断开或轴读数不可用，人工接管已退出。')
      disarm()
      return
    }
    wheelInput = next
    wheelAngle.value = next.angleDegrees
    const current = next.control
    wheelPedalsIdle.value = current.throttle <= .02 && current.brake <= .02
    const elapsed = performance.now() - lastSentAt
    const changed = Math.abs(current.steer - lastSent.steer) > .004
      || Math.abs(current.throttle - lastSent.throttle) > .004 || Math.abs(current.brake - lastSent.brake) > .004
      || current.reverse !== lastSent.reverse
    if (!inFlight && ((changed && elapsed >= 33) || elapsed >= 200)) void send()
    wheelFrame = requestAnimationFrame(watchWheel)
  }

  function toggleReverse() {
    if (enabled.value && wheel.value && wheelPedalsIdle.value) wheelReverse.value = !wheelReverse.value
  }

  function toggle() {
    if (enabled.value) { disarm(); return }
    if (!available.value || !source.value || session) return
    if (wheel.value) {
      const first = sampleWheel(wheel.value)
      if (!first) { onError('方向盘未连接或标定已失效。'); return }
      if (first.control.throttle > .02 || first.control.brake > .02) {
        onError('请松开油门和制动踏板后开启人工接管。')
        return
      }
    }
    const id = crypto.randomUUID?.() ??
      Array.from(crypto.getRandomValues(new Uint8Array(16)), value => value.toString(16).padStart(2, '0')).join('')
    confirmedSession.value = null
    session = { source: source.value, id, seq: 0 }
    enabled.value = true
    void send()
    if (wheel.value) wheelFrame = requestAnimationFrame(watchWheel)
    else timer = setInterval(() => { if (!inFlight) void send() }, 200)
  }

  function keyDown(event: KeyboardEvent) {
    if (!enabled.value || wheel.value || event.defaultPrevented || event.ctrlKey || event.altKey || event.metaKey
      || editing(event.target) || !controls.has(event.code)) return
    event.preventDefault()
    if (!event.repeat && !pressed.has(event.code)) {
      pressed.add(event.code)
      updateKeyboardDirection()
      void send()
    }
  }

  function keyUp(event: KeyboardEvent) {
    if (!pressed.delete(event.code)) return
    if (!editing(event.target)) event.preventDefault()
    updateKeyboardDirection()
    void send()
  }

  const visibility = () => { if (document.hidden) disarm() }
  const focus = (event: FocusEvent) => { if (editing(event.target)) disarm() }
  function onDeviceDisconnected(event: GamepadEvent) {
    const device = wheel.value?.device
    if (enabled.value && device && event.gamepad.index === device.index) {
      onError('方向盘已断开，人工接管已退出。')
      disarm()
    }
  }
  watch([available, () => JSON.stringify(source.value), wheel], ([ready, current, binding], [, previous, priorBinding]) => {
    if (!ready || current !== previous || binding !== priorBinding) disarm()
  }, { flush: 'sync' })
  onMounted(() => {
    window.addEventListener('keydown', keyDown)
    window.addEventListener('keyup', keyUp)
    window.addEventListener('blur', disarm)
    window.addEventListener('pagehide', disarm)
    window.addEventListener('gamepaddisconnected', onDeviceDisconnected)
    document.addEventListener('visibilitychange', visibility)
    document.addEventListener('focusin', focus)
  })
  onBeforeUnmount(() => {
    disposed = true
    disarm()
    window.removeEventListener('keydown', keyDown)
    window.removeEventListener('keyup', keyUp)
    window.removeEventListener('blur', disarm)
    window.removeEventListener('pagehide', disarm)
    window.removeEventListener('gamepaddisconnected', onDeviceDisconnected)
    document.removeEventListener('visibilitychange', visibility)
    document.removeEventListener('focusin', focus)
  })
  return { enabled, stopping, toggle, steeringDisplay, pressedActions, wheelReverse, wheelPedalsIdle, toggleReverse, confirmedSession }
}
