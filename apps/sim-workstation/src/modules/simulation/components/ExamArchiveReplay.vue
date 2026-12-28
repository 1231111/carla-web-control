<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { examApi, type ExamArchiveManifest, type ExamArchivePage } from '../../algorithms/api/exam'
import { ExamReplaySession, type ReplayState } from '../models/examArchiveReplay'

const props = defineProps<{ runId: string; manifest: ExamArchiveManifest; initialPage: ExamArchivePage }>()
const state = ref<ReplayState>({ context: null, frame: null, index: -1, busy: false, playing: false, error: '', frames: [], bookmarks: [] })
const session = new ExamReplaySession((run, seal, offset, signal) => examApi.archivePage(run, seal, offset, signal), value => { state.value = value })
watch(() => [props.runId, props.manifest, props.initialPage] as const, () => session.attach(props.runId, props.manifest, props.initialPage), { immediate: true, flush: 'sync' })
onBeforeUnmount(() => session.dispose())
const frame = computed(() => state.value.frame)
const range = computed(() => {
  const points = [...state.value.frames, ...(frame.value ? [frame.value] : [])].flatMap(value => value.actors.flatMap(actor => actor.polygon))
  if (!points.length) return { x: 0, y: 0, width: 10, height: 10 }
  const xs = points.map(point => point.x), ys = points.map(point => -point.y)
  const x = Math.min(...xs), y = Math.min(...ys), width = Math.max(4, Math.max(...xs) - x), height = Math.max(4, Math.max(...ys) - y)
  const padding = Math.max(width, height) * .12
  return { x: x - padding, y: y - padding, width: width + padding * 2, height: height + padding * 2 }
})
const scale = computed(() => Math.max(range.value.width, range.value.height) / 70)
const paths = computed(() => {
  const segments: Array<{ id: string; points: string }> = []
  const ids = new Set(state.value.frames.flatMap(value => value.actors.map(actor => actor.id)))
  for (const id of ids) {
    let points: string[] = [], previous = -2, start = -1
    const flush = () => { if (points.length) segments.push({ id: id + ':' + start, points: points.join(' ') }); points = [] }
    for (const value of state.value.frames) {
      const actor = value.actors.find(actor => actor.id === id)
      if (!actor) { flush(); previous = -2; continue }
      if (value.index !== previous + 1) { flush(); start = value.index }
      points.push(`${actor.center.x},${-actor.center.y}`); previous = value.index
    }
    flush()
  }
  return segments
})
const cachedRange = computed(() => state.value.frames.length ? `${state.value.frames[0]!.frameId}–${state.value.frames[state.value.frames.length - 1]!.frameId}` : '无')
function seek(event: Event) { void session.seek(Number((event.target as HTMLInputElement).value)) }
function bookmark(event: Event) { const value = (event.target as HTMLSelectElement).value; if (value !== '') void session.seek(Number(value)) }
const number = (value: number) => value.toFixed(6)
</script>

<template>
  <section class="archive-replay" aria-label="封存二维轨迹回放">
    <header><strong>封存轨迹 · 二维 ENU</strong><span>只读原生帧 · 非录像 / 非三维地图 · 不插值</span></header>
    <p class="identity">Run {{ runId }}<small v-if="state.context">封存 {{ state.context.seal }} · 冻结 {{ state.context.frozenSha256 }}</small></p>
    <p v-if="state.error" role="alert">{{ state.error }}；已暂停，不能跳过缺失或不匹配证据。</p>
    <template v-else-if="state.context">
      <div class="transport" aria-label="回放时间轴">
        <button type="button" :disabled="!frame && !state.playing" :aria-label="state.playing ? '暂停归档回放' : '播放归档回放'" @click="state.playing ? session.pause() : session.play()">{{ state.playing ? '暂停' : '播放' }}</button>
        <button type="button" aria-label="上一原始帧" :disabled="state.index <= 0 || state.busy" @click="session.seek(state.index - 1)">‹</button>
        <input aria-label="封存帧进度" type="range" min="0" :max="state.context.refs.length - 1" step="1" :value="Math.max(0, state.index)" @input="seek" />
        <button type="button" aria-label="下一原始帧" :disabled="state.index >= state.context.refs.length - 1 || state.busy" @click="session.seek(state.index + 1)">›</button>
        <span>{{ state.index + 1 }} / {{ state.context.refs.length }}</span>
      </div>
      <div class="event-navigation"><select aria-label="已读取事件定位" @change="bookmark"><option value="">已读取事件 / 判定转换（最多256条）</option><option v-for="value in state.bookmarks" :key="value.index" :value="value.index">{{ value.label }}</option></select><button type="button" :disabled="state.busy || state.index >= state.context.refs.length - 1" @click="session.nextEvent()">定位下一事件</button><span v-if="state.busy" role="status">读取同封存页… 可拖动时间轴取消</span></div>
      <p class="frame-label" aria-live="polite"><template v-if="frame">原始帧 {{ frame.frameId }} · 仿真 {{ number(frame.simTimeSec) }} s · 世界 {{ frame.worldId }}</template><template v-else>正在定位原始帧，旧画面已清除</template></p>
      <svg v-if="frame" role="img" aria-label="原生OBB二维投影与已读取轨迹" :viewBox="`${range.x} ${range.y} ${range.width} ${range.height}`" preserveAspectRatio="xMidYMid meet">
        <title>同 Run 原生包围盒在 ENU XY 平面的投影，北向上</title>
        <g class="tracks"><polyline v-for="path in paths" :key="path.id" :points="path.points" fill="none" :stroke-width="scale * .22" /></g>
        <g v-for="actor in frame.actors" :key="actor.id" :class="{ ego: state.context.testedIds.includes(actor.id) }" class="native-actor">
          <polygon :points="actor.polygon.map(point => `${point.x},${-point.y}`).join(' ')" :stroke-width="scale * .2" />
          <line :x1="actor.center.x" :y1="-actor.center.y" :x2="actor.center.x + actor.axes[0]!.x * actor.halfExtents.x" :y2="-actor.center.y - actor.axes[0]!.y * actor.halfExtents.x" :stroke-width="scale * .25" />
          <text :x="actor.center.x" :y="-actor.center.y - scale" :font-size="scale * 1.15" text-anchor="middle">{{ actor.id }} · {{ actor.nativeId }}</text>
        </g>
      </svg>
      <p class="scope">X 东 / Y 北，单位米。仅冻结参与者OBB覆盖；不绘制未知地图建筑，静态地图接触仍以原生事件显示。仅显示已读取最多32帧：{{ cachedRange }}；折线连接连续原始采样点，不生成中间帧。分页等待会暂停播放，不跳帧。服务端按同 seal 核验原件SHA，浏览器核对清单顺序与引用。</p>
      <template v-if="frame">
        <details><summary>本帧原生姿态与 OBB</summary><table><thead><tr><th>参与者 / 原生ID</th><th>OBB中心 ENU m</th><th>半尺寸 m</th><th>原生原点 / 航向</th></tr></thead><tbody><tr v-for="actor in frame.actors" :key="actor.id"><td>{{ actor.id }} / {{ actor.nativeId }}</td><td>{{ number(actor.center.x) }}, {{ number(actor.center.y) }}, {{ number(actor.center.z) }}</td><td>{{ number(actor.halfExtents.x) }}, {{ number(actor.halfExtents.y) }}, {{ number(actor.halfExtents.z) }}</td><td><template v-if="actor.origin">{{ number(actor.origin.x) }}, {{ number(actor.origin.y) }}, {{ number(actor.origin.z) }} / {{ number(actor.yawRad!) }} rad</template><template v-else>未单独归档原点；上图按原生OBB轴投影</template></td></tr></tbody></table><small>本帧封存引用SHA：{{ frame.sha256 }}</small></details>
        <details open><summary>本帧安全观测与判定轨迹</summary><p v-for="pair in frame.overlaps" :key="pair.sourceId">{{ pair.sourceId }} · {{ pair.overlap ? '原生OBB重叠' : '原生OBB分离' }} · signedGap {{ number(pair.signedGapM) }} m</p><p v-if="!frame.overlaps.length">冻结几何组为空；不推断未覆盖对象无碰撞。</p><p v-for="value in frame.checkpoints" :key="value.vehicleId">{{ value.vehicleId }} · {{ value.collisionVerdict }} / {{ value.evidenceStatus }} · 事件累计 {{ value.observedEventCount }} / 几何接触累计 {{ value.geometryContactCount }} <strong v-if="value.transition">本帧判定转换</strong><small>{{ value.reasons.join('；') }} · 暂定 final=false，非最终通过结论</small></p><p v-if="!frame.checkpoints.length">本档未收录判定检查点，不能补造转换。</p><ul v-if="frame.events.length"><li v-for="event in frame.events" :key="event.id">{{ event.kind }} · {{ event.sourceId }} · 发生帧 {{ event.eventFrameId }}<span v-if="event.eventSimTimeSec !== null">（{{ number(event.eventSimTimeSec) }} s）</span> · 交付帧 {{ event.receivedAtFrameId ?? '未交付' }}<span v-if="event.receivedAtSimTimeSec !== null">（{{ number(event.receivedAtSimTimeSec) }} s）</span><small>{{ event.detail }}</small></li></ul><p v-else>本帧无已记录事件或转换；不表示整段Run已通过。</p></details>
      </template>
    </template>
  </section>
</template>

<style scoped>
.archive-replay{border:1px solid var(--aw-border,#334155);border-radius:6px;padding:12px;min-width:0}.archive-replay header,.transport,.event-navigation{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.archive-replay header{justify-content:space-between}.archive-replay small,.scope,.identity{color:var(--aw-text-secondary,#64748b);overflow-wrap:anywhere}.archive-replay small{display:block}.archive-replay p{margin:8px 0}.archive-replay button,.archive-replay select{font:inherit;padding:5px 8px;max-width:100%;border:1px solid var(--aw-border,#475569);border-radius:4px;background:var(--aw-panel,#fff);color:inherit}.archive-replay button:disabled{opacity:.45}.transport input{flex:1;min-width:120px}.event-navigation{margin-top:8px}.event-navigation select{flex:1;min-width:180px}.frame-label{font-variant-numeric:tabular-nums}.archive-replay svg{display:block;width:100%;height:300px;background:#0b1120;border-radius:4px}.tracks{stroke:#64748b;opacity:.65}.native-actor{fill:#38bdf830;stroke:#38bdf8}.native-actor.ego{fill:#22c55e30;stroke:#22c55e}.native-actor text{fill:#f8fafc;stroke:none}.archive-replay [role=alert]{color:var(--aw-danger,#ef4444)}.archive-replay table{width:100%;border-collapse:collapse;font-size:12px}.archive-replay th,.archive-replay td{padding:5px;text-align:left;border-bottom:1px solid var(--aw-border,#334155)}.archive-replay details{margin-top:10px}.archive-replay summary{cursor:pointer}.scope{font-size:12px}.archive-replay ul{padding-left:20px}
</style>
