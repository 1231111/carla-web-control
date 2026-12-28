<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { cloneSceneValue, type SceneActor } from './sceneDocument'
import { nativeReference } from './nativeAssets'
import { normalizeSceneScript, scriptMetrics, type SceneScript, type ScriptAction, type ScriptEvent, type ScriptMetric, type ScriptTrigger } from './sceneScript'
const props = defineProps<{ actor?: SceneActor; actors: readonly SceneActor[]; script?: SceneScript; readonly: boolean; eventId?: string; revision: number }>()
const emit = defineEmits<{ actor: [value: SceneActor]; script: [value: SceneScript]; advanced: []; dirty: [value: boolean] }>()
const tab = ref('actor'), actor = ref<SceneActor>(), script = ref<SceneScript>(), error = ref(''), changed = ref(false)
watch(changed, value => emit('dirty', value), { flush: 'sync' })
function chooseTab(value: string) { if (changed.value) { error.value = '先应用或放弃当前属性修改，再切换分类。'; return }; tab.value = value; error.value = '' }
function reset() { actor.value = props.actor ? cloneSceneValue(props.actor) : undefined; script.value = props.script ? cloneSceneValue(props.script) : undefined; error.value = ''; changed.value = false }
watch(() => props.revision, reset, { immediate: true })
watch(() => props.actor?.id, () => { reset(); tab.value = 'actor' })
watch(() => props.eventId, value => { if (value) { reset(); tab.value = 'events' } })
const events = computed(() => script.value?.events.filter(e => props.eventId ? e.id === props.eventId : props.actor ? e.actorId === props.actor.id : true) || [])
const rules = computed(() => script.value?.evaluations.filter(r => !props.actor || r.actorId === props.actor.id || r.targetId === props.actor.id) || [])
const targets = computed(() => props.actors.filter(a => a.role !== 'ego'))
function addRoutePoint() {
  if (!actor.value || props.readonly || actor.value.role === 'static') return
  const { x, y, z } = actor.value.pose
  actor.value.route.push({ x, y, z }); changed.value = true
}
function removeRoutePoint(index: number) {
  if (!actor.value || props.readonly || actor.value.role === 'static' || index < 0 || index >= actor.value.route.length) return
  actor.value.route.splice(index, 1); changed.value = true
}
function id(prefix: string) { return prefix + '-' + crypto.randomUUID() }
function addEvent() {
  if (!script.value) return
  const owner = targets.value.find(a => a.id === props.actor?.id) || targets.value[0]
  if (!owner) { error.value = '请先添加参与者或交通灯；主车不能由剧本驾驶。'; return }
  script.value.events.push({ id: id('event'), name: '新事件', actorId: owner.id, trigger: { type: 'time', value: 0, comparison: 'at-least' },
    action: owner.kind === 'traffic-light' ? { type: 'signal-state', signalState: 'red' } : { type: 'hold' }, durationS: 1 }); changed.value = true
}
function changeTrigger(e: ScriptEvent, type: ScriptTrigger['type']) {
  const ego = props.actors.find(a => a.role === 'ego'), other = props.actors.find(a => a.id !== ego?.id), previous = script.value?.events.find(other => other.id !== e.id)
  e.trigger = { type, value: 0, comparison: type === 'distance' || type === 'distance-to-line' ? 'at-most' : 'at-least',
    ...(type === 'distance' ? { actorId: ego?.id, targetId: other?.id } : type === 'distance-to-line' ? { actorId: ego?.id, stopLineId: script.value?.stopLines[0]?.id } : type === 'speed' ? { actorId: ego?.id } : type === 'after-event' ? { eventId: previous?.id } : {}) }; changed.value = true
}
function changeAction(e: ScriptEvent, type: ScriptAction['type']) {
  e.action = { type, ...(['set-speed', 'follow-route', 'change-lane'].includes(type) ? { speedMps: 0, accelerationMps2: 2 } : {}),
    ...(type === 'signal-state' ? { signalState: 'red' as const } : {}), ...(type === 'change-lane' ? { targetLane: { roadId: '', laneId: -1 } } : {}) }; changed.value = true
}
function addRule() {
  const owner = props.actor || props.actors.find(a => a.role === 'ego')
  if (!script.value || !owner) return
  script.value.evaluations.push({ id: id('rule'), metric: 'collision-count', actorId: owner.id, comparison: 'at-most', threshold: 0, required: true }); changed.value = true
}
function changeMetric(rule: SceneScript['evaluations'][number], metric: ScriptMetric) {
  rule.metric = metric; rule.comparison = metric === 'minimum-gap' ? 'at-least' : 'at-most'; delete rule.targetId; delete rule.stopLineId; delete rule.overtaking
  if (['minimum-gap', 'overtaking-time'].includes(metric)) rule.targetId = props.actors.find(a => a.id !== rule.actorId)?.id
  if (['red-light-violations', 'stop-before-line'].includes(metric)) rule.stopLineId = script.value?.stopLines[0]?.id
  if (metric === 'overtaking-time') rule.overtaking = { triggerDistanceM: 25, earliestLaneChangeS: 2, targetLane: { roadId: '', laneId: -1 }, maxAccelerationMps2: 3, completionGapM: 8, returnToOriginLane: true }
  changed.value = true
}
function addLine() {
  const signal = props.actors.find(a => a.kind === 'traffic-light')
  if (!signal || !script.value) { error.value = '先从资产库添加真实交通灯，再设置停止线。'; return }
  script.value.stopLines.push({ id: id('line'), name: '停止线', signalActorId: signal.id, start: { x: signal.pose.x - 1, y: signal.pose.y - 2, z: 0 }, end: { x: signal.pose.x - 1, y: signal.pose.y + 2, z: 0 }, approachYawDeg: 0 }); changed.value = true
}
function apply() {
  try { error.value = ''; if (tab.value === 'actor' && actor.value) emit('actor', cloneSceneValue(actor.value)); else if (script.value) emit('script', normalizeSceneScript(script.value)) }
  catch (e) { error.value = e instanceof Error ? e.message : '属性未应用' }
}
</script>
<template>
  <aside class="properties" aria-label="剧本属性">
    <header><b>{{ actor?.name || '剧本属性' }}</b><small>{{ actor?.role==='ego'?'被测算法控制':'参数应用后与画布、时间轴同步' }}</small></header>
    <nav><button v-for="t in [{id:'actor',name:'参与者'},{id:'events',name:'事件'},{id:'lines',name:'停止线'},{id:'rules',name:'判定'}]" :key="t.id" :aria-pressed="tab===t.id" @click="chooseTab(t.id)">{{ t.name }}</button></nav>
    <div class="body" @input="changed=true" @change="changed=true"><fieldset :disabled="readonly">
      <template v-if="tab==='actor'">
        <p v-if="!actor">在画布或左侧选择参与者，编辑初始速度、路线和位姿。</p>
        <template v-else>
          <label>名称<input v-model="actor.name" maxlength="256"/></label>
          <label>初始速度 (m/s)<input type="number" v-model.number="actor.speedMps" min="0" :max="actor.kind==='pedestrian'?3:60" step="0.1" :disabled="actor.role==='static'"/></label>
          <div class="grid"><label v-for="k in ['x','y','z','yawDeg'] as const" :key="k">{{ k==='yawDeg'?'航向 (°)':k+' (m)' }}<input type="number" v-model.number="actor.pose[k]" step="0.1" :disabled="!!actor.nativeBinding"/></label></div>
          <p v-if="actor.nativeBinding">地图原生灯位姿固定，不支持移动或旋转；不是可重新摆放的自制灯。</p><template v-if="actor.role!=='static'"><h4>路线 · {{ actor.route.length }} 点</h4><p v-if="actor.role==='ego'&&nativeReference(actor)">当前原生正式运行要求主车路线为空；非空路线或行为会在预检被 native_vut_double_control 阻断。请在正式任务的 task.route 配置并冻结被测对象导航目标，主车由被测对象控制。</p><p v-else-if="actor.role==='ego'">路线仅作导航目标，不得给主车设置事件控制。</p><p>画布工具选择“路线”可画点、拖点；下方可精确编辑。</p><div v-for="(p,i) in actor.route" :key="i" class="point"><b>{{ i+1 }}</b><input v-for="k in ['x','y','z'] as const" :key="k" :aria-label="`路线点${i+1}${k}`" type="number" v-model.number="p[k]" step="0.1"/><button @click="removeRoutePoint(i)">删</button></div><button @click="addRoutePoint">添加路线点</button></template>
          <button @click="emit('advanced')">详细对象编辑</button>
          <details><summary>精确资产证据</summary><p>{{ actor.assetId }} @ {{ actor.assetVersion }}</p><code>{{ actor.assetDigest || '旧文档未锁定原件摘要' }}</code><p>登记成功不代表已完成原生加载或测试。</p></details>
        </template>
      </template>
      <template v-if="tab==='events'">
        <p>一次触发；时长结束才满足后置依赖。信号状态保持到下次灯态事件。相同帧按保存顺序处理。</p><button @click="addEvent">添加事件</button>
        <article v-for="e in events" :key="e.id">
          <label>事件名<input v-model="e.name" maxlength="256"/></label><label>受控参与者<select v-model="e.actorId"><option v-for="a in targets" :key="a.id" :value="a.id">{{ a.name }}</option></select></label>
          <label>触发方式<select :value="e.trigger.type" @change="changeTrigger(e,($event.target as HTMLSelectElement).value as ScriptTrigger['type'])"><option value="time">仿真时间</option><option value="distance">参与者净间距</option><option value="distance-to-line">到停止线距离</option><option value="speed">参与者速度</option><option value="after-event">前置事件完成后</option></select></label>
          <label v-if="['distance','distance-to-line','speed'].includes(e.trigger.type)">观察对象<select v-model="e.trigger.actorId"><option v-for="a in actors" :key="a.id" :value="a.id">{{ a.name }}</option></select></label>
          <label v-if="e.trigger.type==='distance'">参照对象<select v-model="e.trigger.targetId"><option v-for="a in actors.filter(a=>a.id!==e.trigger.actorId)" :key="a.id" :value="a.id">{{ a.name }}</option></select></label>
          <label v-if="e.trigger.type==='distance-to-line'">停止线<select v-model="e.trigger.stopLineId"><option v-for="l in script?.stopLines" :key="l.id" :value="l.id">{{ l.name }}</option></select></label>
          <label v-if="e.trigger.type==='after-event'">前置事件<select v-model="e.trigger.eventId"><option v-for="prev in script?.events.filter(p=>p.id!==e.id)" :key="prev.id" :value="prev.id">{{ prev.name }}</option></select></label>
          <div class="grid"><label>比较<select v-model="e.trigger.comparison" :disabled="e.trigger.type==='after-event'"><option value="at-least">≥</option><option value="at-most">≤</option></select></label><label>阈值 / 延迟<input type="number" min="0" step="0.1" v-model.number="e.trigger.value"/></label></div>
          <label>动作<select :value="e.action.type" @change="changeAction(e,($event.target as HTMLSelectElement).value as ScriptAction['type'])"><option value="hold">保持</option><option value="set-speed">变速</option><option value="follow-route">沿保存路线行驶</option><option value="change-lane">确定性变道</option><option value="signal-state">切换信号灯</option></select></label>
          <label v-if="e.action.type==='signal-state'">灯色<select v-model="e.action.signalState"><option value="red">红</option><option value="yellow">黄</option><option value="green">绿</option></select></label>
          <template v-if="e.action.speedMps!==undefined"><div class="grid"><label>目标速度 (m/s)<input type="number" min="0" max="60" step="0.1" v-model.number="e.action.speedMps"/></label><label>加速度 (m/s²)<input type="number" min="0.01" max="30" step="0.1" v-model.number="e.action.accelerationMps2"/></label></div></template>
          <div v-if="e.action.targetLane" class="grid"><label>目标 roadId<input v-model="e.action.targetLane.roadId"/></label><label>目标 laneId<input type="number" v-model.number="e.action.targetLane.laneId"/></label></div>
          <label>持续时间 (s)<input type="number" min="0.01" max="86400" step="0.05" v-model.number="e.durationS"/></label>
          <button @click="script!.events=script!.events.filter(row=>row.id!==e.id)">删除事件</button>
        </article><p v-if="!events.length">此选择下没有事件；主车由算法逐帧控制。</p>
      </template>
      <template v-if="tab==='lines'">
        <p>停止线坐标进入同一场景版本，接近方向用于有符号距离与越线判定。</p><button @click="addLine">添加停止线</button>
        <article v-for="l in script?.stopLines" :key="l.id"><label>名称<input v-model="l.name"/></label><label>关联交通灯<select v-model="l.signalActorId"><option v-for="a in actors.filter(a=>a.kind==='traffic-light')" :key="a.id" :value="a.id">{{ a.name }}</option></select></label><h4>起点 / 终点 (m)</h4><div v-for="p in [l.start,l.end]" class="point"><input v-for="k in ['x','y','z'] as const" :key="k" :aria-label="`停止线${k}`" type="number" v-model.number="p[k]" step="0.1"/></div><label>接近方向 (°)<input type="number" min="-180" max="180" v-model.number="l.approachYawDeg"/></label><button @click="script!.stopLines=script!.stopLines.filter(row=>row.id!==l.id)">删除停止线</button></article>
      </template>
      <template v-if="tab==='rules'">
        <p>目标是评价约束，不是给被测算法预写控制答案。阈值随发布版本冻结。</p><button @click="addRule">添加判定规则</button>
        <article v-for="r in rules" :key="r.id"><label>判定指标<select :value="r.metric" @change="changeMetric(r,($event.target as HTMLSelectElement).value as ScriptMetric)"><option v-for="(m,key) in scriptMetrics" :key="key" :value="key">{{ m.label }}</option></select></label>
          <label>被评价对象<select v-model="r.actorId"><option v-for="a in actors" :key="a.id" :value="a.id">{{ a.name }}</option></select></label>
          <label v-if="['minimum-gap','overtaking-time'].includes(r.metric)">参照对象<select v-model="r.targetId"><option v-for="a in actors.filter(a=>a.id!==r.actorId)" :key="a.id" :value="a.id">{{ a.name }}</option></select></label>
          <label v-if="['red-light-violations','stop-before-line'].includes(r.metric)">停止线<select v-model="r.stopLineId"><option v-for="l in script?.stopLines" :key="l.id" :value="l.id">{{ l.name }}</option></select></label>
          <label>{{ r.comparison==='at-least'?'至少':'不超过' }} ({{ scriptMetrics[r.metric].unit }})<input type="number" min="0" step="0.1" v-model.number="r.threshold"/></label>
          <template v-if="r.overtaking"><div class="grid"><label>超车触发距离 (m)<input type="number" v-model.number="r.overtaking.triggerDistanceM"/></label><label>最早变道时机 (s)<input type="number" v-model.number="r.overtaking.earliestLaneChangeS"/></label><label>目标 roadId<input v-model="r.overtaking.targetLane.roadId"/></label><label>目标 laneId<input type="number" v-model.number="r.overtaking.targetLane.laneId"/></label><label>加速度上限 (m/s²)<input type="number" step="0.1" v-model.number="r.overtaking.maxAccelerationMps2"/></label><label>超越净距 (m)<input type="number" v-model.number="r.overtaking.completionGapM"/></label><label><input type="checkbox" v-model="r.overtaking.returnToOriginLane"/>完成超越后回原车道</label></div></template>
          <label class="check"><input type="checkbox" v-model="r.required"/>此规则必须通过</label><button @click="script!.evaluations=script!.evaluations.filter(row=>row.id!==r.id)">删除规则</button>
        </article>
      </template>
    </fieldset></div>
    <footer><p v-if="!script&&tab!=='actor'">先在左侧选择剧本模板，建立可发布剧本。</p><p v-if="error" role="alert">{{ error }}</p><span v-if="changed">修改尚未应用到场景</span><button v-if="changed" @click="reset">放弃本次属性修改</button><button :disabled="readonly||!changed" @click="apply">应用{{ tab==='actor'?'参与者':'剧本' }}修改</button></footer>
  </aside>
</template>
<style scoped>
.properties{display:flex;flex-direction:column;height:100%;min-height:0;background:#111827;color:#f8fafc;border-left:1px solid #334155;font-size:12px}header{padding:14px;border-bottom:1px solid #334155}header b,header small{display:block}small{color:#94a3b8;margin-top:7px;font-size:10px}nav{display:flex;padding:8px;gap:4px;border-bottom:1px solid #334155}button,input,select{font:inherit;min-width:0;box-sizing:border-box;color:#f8fafc;border:1px solid #334155;border-radius:4px;background:#1e293b;padding:7px}button{cursor:pointer}button:disabled{opacity:.45;cursor:default}nav button{flex:1;padding:6px 2px}nav button[aria-pressed=true]{background:#1d4ed8}.body{padding:12px;overflow:auto;min-height:0;flex:1}fieldset{border:0;margin:0;padding:0;min-width:0}fieldset:disabled{opacity:.8}label{display:flex;flex-direction:column;gap:5px;margin-bottom:11px;color:#cbd5e1;font-size:11px}input,select{width:100%}.grid{display:grid;grid-template-columns:1fr 1fr;gap:8px}.point{display:flex;gap:4px;margin:8px 0;align-items:center}.point input{width:0;flex:1}.point button{padding:5px}article{border-top:1px solid #334155;margin-top:14px;padding-top:14px}p{font-size:11px;color:#94a3b8;line-height:1.7}h4{font-size:12px;font-weight:500}details{margin:16px 0}summary{cursor:pointer;color:#94a3b8}code{font-size:10px;overflow-wrap:anywhere}.check{flex-direction:row;align-items:center}.check input{width:auto}footer{padding:10px 12px;border-top:1px solid #334155}footer button{width:100%;background:#1d4ed8}footer p,footer span{display:block;color:#fbbf24;font-size:11px;margin:0 0 8px}
</style>
