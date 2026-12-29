<script lang="ts">
import type { SceneActor } from './sceneComposer'
export type ActorEditFields = Pick<SceneActor,'id'|'name'|'pose'|'speedMps'|'route'|'behaviors'|'dynamicsProfile'>
</script>
<script setup lang="ts">
import { computed, onMounted, ref, toRaw, watch } from 'vue'
import { assetKindLabels } from './assetTypes'
import VehicleDynamicsSummary from './VehicleDynamicsSummary.vue'
import VehicleDynamicsEditor from './VehicleDynamicsEditor.vue'
import { nativeReference } from './nativeAssets'
import { authoringWriteState, operationState, type AuthoringOperation } from './authoringWriteState'
import type { DynamicsProfileRef } from './vehicleDynamics'
import { normalizeBehaviorAction, normalizeBehaviorTrigger, type SceneBehavior, type SceneTrigger, type MigrationActorDraft } from './sceneComposer'
const props = defineProps<{ actor: SceneActor | MigrationActorDraft; actors: readonly (SceneActor | MigrationActorDraft)[]; nativeDynamics?: boolean; readonly?: boolean; applying?: boolean; error?: string }>()
const emit = defineEmits<{ close: [preserveUnknown?: boolean]; apply: [actor: ActorEditFields]; 'operation-state': [operation: AuthoringOperation] }>()
const draft = ref<ActorEditFields & Pick<SceneActor,'role'> & Partial<Pick<SceneActor,'kind'>>>({ id: props.actor.id, name: props.actor.name ?? '', role: props.actor.role, kind: props.actor.kind,
  pose: structuredClone(toRaw(props.actor.pose)), speedMps: props.actor.speedMps, route: structuredClone(toRaw(props.actor.route)), behaviors: structuredClone(toRaw(props.actor.behaviors)) }), tab = ref<'pose' | 'route' | 'behavior' | 'asset'>('pose'), host = ref<HTMLElement>()
const roles = { ego: '主车', traffic: '交通参与者', static: '静态对象' }
const actions: Record<SceneBehavior['action'], string> = { follow: '跟车', 'cut-in': '切入', cross: '横穿', 'wrong-way': '逆行', 'run-red-light': '闯红灯', 'set-speed': '变速', stop: '停车' }
const triggers: Record<SceneTrigger['type'], string> = { time: '时间', distance: '距离', speed: '速度' }
const others = computed(() => props.actors.filter(actor => actor.id !== draft.value.id))
const poseFixed = computed(() => 'nativeBinding' in props.actor && !!props.actor.nativeBinding)
const nativeDynamics = computed(() => props.nativeDynamics && props.actor.kind === 'vehicle' && 'assetDigest' in props.actor && nativeReference(props.actor as SceneActor))
const dynamicsProfile = ref<DynamicsProfileRef | undefined>(props.actor.dynamicsProfile ? structuredClone(toRaw(props.actor.dynamicsProfile)) : undefined)
const dynamicsOperation = ref<AuthoringOperation>({ pending: false, unknown: false })
const confirmUnknownClose = ref(false)
const operationLocked = computed(() => props.applying || dynamicsOperation.value.pending || dynamicsOperation.value.unknown)
function operationChanged(value: AuthoringOperation) { dynamicsOperation.value = value; emit('operation-state', value) }
// A remounted dialog must observe the existing write lock before its asset tab is opened.
watch(() => nativeDynamics.value ? operationState(authoringWriteState('vehicle-dynamics:' + props.actor.blueprintId)) : { pending: false, unknown: false }, operationChanged, { immediate: true, flush: 'sync' })
function profileChanged(value: DynamicsProfileRef | undefined) { if (!props.readonly && !props.applying) dynamicsProfile.value = value }
function close() {
  if (dynamicsOperation.value.pending) return
  if (dynamicsOperation.value.unknown) { confirmUnknownClose.value = true; return }
  emit('close')
}
function exitUnknown() { if (!dynamicsOperation.value.pending && dynamicsOperation.value.unknown) emit('close', true) }
function actionChanged(index: number) { const behavior = draft.value.behaviors[index]; draft.value.behaviors[index] = normalizeBehaviorAction(behavior, behavior.action) }
function triggerChanged(index: number) { const behavior = draft.value.behaviors[index]; draft.value.behaviors[index] = normalizeBehaviorTrigger(behavior, behavior.trigger.type) }
function addBehavior() { draft.value.behaviors.push({ action: 'set-speed', speedMps: 0, trigger: { type: 'time', value: 0, comparison: 'at-least' } }) }
function addPoint() { const { x, y, z } = draft.value.pose; draft.value.route.push({ x, y, z }) }
function optionalSpeed(index: number) { if ((draft.value.behaviors[index].speedMps as unknown) === '') delete draft.value.behaviors[index].speedMps }
function apply() {
  if (props.readonly || operationLocked.value) return
  const {id,name,pose,speedMps,route,behaviors}=toRaw(draft.value)
  emit('apply', structuredClone({id,name,pose,speedMps,route,behaviors, ...(nativeDynamics.value ? { dynamicsProfile: dynamicsProfile.value ? toRaw(dynamicsProfile.value) : undefined } : {})}))
}
function keydown(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); close(); return }
  if (event.key !== 'Tab') return
  const nodes = [...host.value!.querySelectorAll<HTMLElement>('button,input,select,textarea,[tabindex="0"]')].filter(node => !node.matches(':disabled') && node.getClientRects().length), first = nodes[0], last = nodes[nodes.length - 1]
  if (event.shiftKey && (document.activeElement === first || document.activeElement === host.value)) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === host.value)) { event.preventDefault(); first?.focus() }
}
onMounted(() => host.value?.focus())
</script>
<template>
  <div class="editor-scrim"><section ref="host" class="editor-dialog" role="dialog" aria-modal="true" aria-labelledby="actor-title" tabindex="-1" @keydown="keydown">
    <header><div><h2 id="actor-title">{{ readonly ? '对象只读详情' : '编辑对象' }}</h2><p>{{ actor.name||'名称待补充' }} · {{ actor.kind?assetKindLabels[actor.kind]:'分类待绑定' }} · {{ roles[actor.role] }}</p></div><button :disabled="dynamicsOperation.pending" @click="close" aria-label="关闭对象编辑">×</button></header>
    <nav aria-label="对象编辑页签"><button v-for="(label,key) in {pose:'位置与速度',route:'路线点',behavior:'触发与动作',asset:'资产详情'}" :key="key" :class="{active:tab===key}" :disabled="applying || dynamicsOperation.pending" @click="tab=key">{{ label }}<small v-if="key==='route'">{{ draft.route.length }}</small><small v-if="key==='behavior'">{{ draft.behaviors.length }}</small></button></nav>
    <div class="body">
      <fieldset :disabled="readonly || operationLocked">
        <section v-if="tab==='pose'" class="fields">
          <label class="wide">对象名称<input v-model="draft.name" maxlength="256"/></label><label>冻结角色<input :value="roles[draft.role]" readonly/></label>
          <div class="caption wide">世界坐标采用东、北、上（米）；航向由正东向正北逆时针增加。</div>
          <label>东坐标（米）<input v-model.number="draft.pose.x" :disabled="poseFixed" type="number" step="any"/></label><label>北坐标（米）<input v-model.number="draft.pose.y" :disabled="poseFixed" type="number" step="any"/></label><label>高程（米）<input v-model.number="draft.pose.z" :disabled="poseFixed" type="number" step="any"/></label><label>航向（度）<input v-model.number="draft.pose.yawDeg" :disabled="poseFixed" type="number" step="any" min="-180" max="180"/></label><label>初始速度（米/秒）<input v-model.number="draft.speedMps" type="number" step="any" :disabled="readonly || draft.role==='static'"/></label>
          <p v-if="poseFixed" class="caption wide">地图原生灯位姿固定，不支持重定位；此引用不是可移动的自制模型。</p><p v-if="draft.role==='static'" class="caption wide">静态对象不设置行驶速度、路线或驾驶动作。</p>
        </section>
        <section v-else-if="tab==='route'"><div class="section-head"><b>路线点 · 世界坐标</b><button @click="addPoint" :disabled="readonly || draft.role==='static' || draft.route.length>=4096">添加当前位置</button></div><p class="caption">也可在视口选择“路线”工具放置或拖动点。完整路线至少两点，相邻点不能重合。</p><p v-if="!draft.route.length" class="empty">尚未设置路线，未生成示意路径。</p><div v-for="(point,index) in draft.route" :key="index" class="point-row"><b>{{ index+1 }}</b><label>东<input v-model.number="point.x" type="number" step="any"/></label><label>北<input v-model.number="point.y" type="number" step="any"/></label><label>上<input v-model.number="point.z" type="number" step="any"/></label><button @click="draft.route.splice(index,1)" aria-label="删除路线点">删除</button></div></section>
        <section v-else-if="tab==='behavior'"><div class="section-head"><b>条件触发与动作</b><button @click="addBehavior" :disabled="readonly || draft.role==='static' || draft.behaviors.length>=256">添加动作</button></div><p class="caption">这里只编排场景文档；尚未向 CARLA 下发或执行。动作按当前文档顺序保存。</p><p v-if="!draft.behaviors.length" class="empty">尚未编排动作。</p><div v-for="(behavior,index) in draft.behaviors" :key="index" class="behavior-row"><div class="section-head"><b>动作 {{ index+1 }}</b><button class="remove" @click="draft.behaviors.splice(index,1)">移除动作</button></div><div class="fields"><label>动作<select v-model="behavior.action" @change="actionChanged(index)"><option v-for="(label,key) in actions" :key="key" :value="key">{{ label }}</option></select></label><label>触发类型<select v-model="behavior.trigger.type" @change="triggerChanged(index)"><option v-for="(label,key) in triggers" :key="key" :value="key">{{ label }}</option></select></label><label>触发阈值（{{ behavior.trigger.type==='time'?'秒':behavior.trigger.type==='distance'?'米':'米/秒' }}）<input v-model.number="behavior.trigger.value" type="number" step="any" min="0"/></label><label>比较条件<select v-model="behavior.trigger.comparison"><option value="at-least">不小于</option><option value="at-most">不大于</option></select></label><label v-if="behavior.trigger.type==='distance'">距离参照（必选）<select v-model="behavior.trigger.targetId"><option :value="undefined">请选择参照对象</option><option v-for="other in others" :key="other.id" :value="other.id">{{ other.name }}</option></select></label><label>{{ behavior.action==='follow'?'跟随车辆（必选）':'动作参照（可选）' }}<select v-model="behavior.targetId"><option :value="undefined">不指定</option><option v-for="other in others.filter(row=>behavior.action!=='follow'||row.kind==='vehicle')" :key="other.id" :value="other.id">{{ other.name }}</option></select></label><label v-if="behavior.action!=='stop'">目标速度（米/秒{{ behavior.action==='set-speed'?'，必填':'，可选' }}）<input v-model.number="behavior.speedMps" type="number" step="any" min="0" @change="optionalSpeed(index)"/></label><p v-else class="caption">停车动作的目标速度为零。</p></div></div></section>
      </fieldset>
      <section v-if="tab==='asset'" class="asset-details"><dl><dt>资产编号</dt><dd>{{ actor.assetId||'未绑定，须显式选择已登记资产' }}</dd><dt>冻结资产版本</dt><dd>{{ actor.assetVersion?`第 ${actor.assetVersion} 版`:'版本缺失，不猜测' }}</dd><dt>蓝图标识（仅详情，待引擎核验）</dt><dd>{{ actor.blueprintId||'未提供' }}</dd><dt>场景对象编号</dt><dd>{{ actor.id }}</dd></dl><VehicleDynamicsEditor v-if="nativeDynamics && !readonly" :blueprint-id="actor.blueprintId ?? ''" :model-value="dynamicsProfile" :disabled="readonly || applying" @update:model-value="profileChanged" @operation-state="operationChanged"/><VehicleDynamicsSummary v-else-if="actor.kind === 'vehicle'" :profile="actor.dynamicsProfile" :blueprint-id="actor.blueprintId ?? ''"/><p class="caption">{{ nativeDynamics ? '原生车辆可选择同蓝图的精确动力学版本；应用修改后随场景保存，未绑定时保留原生默认参数。' : '动力学继承已登记资产的精确版本；修改资产须在资产制作入口显式保存新版本。' }}</p></section>
      <details v-if="'legacyBehavior' in actor" class="legacy-details"><summary>原始行为与触发（只读，须逐项复核）</summary><pre>{{ JSON.stringify({behavior:actor.legacyBehavior,trigger:actor.legacyTrigger},null,2) }}</pre></details>
      <section v-if="confirmUnknownClose && dynamicsOperation.unknown" class="error" role="alert"><p>动力学写入结果未知。退出不会应用本次对象修改；未决记录仍在本会话保留，重新打开同蓝图设计仍会锁定，禁止重复提交。</p><button :disabled="dynamicsOperation.pending" @click="exitUnknown">确认退出并保留未决记录</button><button @click="confirmUnknownClose=false">继续只读核对</button></section><p v-if="error" class="error" role="alert">{{ error }}</p>
    </div><footer><span>{{ readonly?'当前历史或档案只读；另存并解析后才可编辑。':'编辑副本，应用后作为一次可撤销操作。' }}</span><button :disabled="dynamicsOperation.pending" @click="close">{{ readonly?'关闭':'取消' }}</button><button v-if="!readonly" class="primary" :disabled="operationLocked" @click="apply">{{ applying ? '核对精确版本中…' : '应用修改' }}</button></footer>
  </section></div>
</template>
<style scoped>
.editor-scrim{position:fixed;inset:0;z-index:70;background:#07111d88;display:flex;align-items:center;justify-content:center}.editor-dialog{width:800px;max-width:calc(100vw - 32px);max-height:calc(100vh - 48px);display:flex;flex-direction:column;border-radius:14px;background:#10212af5;backdrop-filter:blur(18px);color:#e5eff5;box-shadow:0 20px 75px #0005}header{display:flex;justify-content:space-between;align-items:flex-start;padding:20px 24px 12px;gap:14px}h2{font-size:18px;margin:0}header p{font-size:12px;color:#93aebb;margin:8px 0 0}header>button{font-size:21px;background:transparent;padding:0 3px}button,input,select{font:inherit;font-size:12px;border:0;border-radius:6px;background:#254151;color:#dfedf5;padding:8px 11px;min-width:0;box-sizing:border-box}button{cursor:pointer}button:disabled{opacity:.45;cursor:default}.primary{background:#247bbb}nav{display:flex;gap:6px;padding:0 24px 12px;border-bottom:1px dashed #35505e;flex-wrap:wrap}nav button{background:transparent;color:#91afbf}nav .active{background:#24485e;color:#e7f3fa}small{font-size:10px;margin-left:7px;color:#86adbf}.body{padding:16px 24px;overflow:auto;min-height:0}fieldset{border:0;padding:0;margin:0;min-width:0}fieldset:disabled input,fieldset:disabled select{opacity:.65}.fields{display:grid;grid-template-columns:1fr 1fr;gap:14px 24px}.fields label{display:flex;flex-direction:column;gap:7px;font-size:11px;color:#a2bbc9}.fields input,.fields select{width:100%;background:#1c3443;border:1px solid #3b5666}.wide{grid-column:1/-1}.caption{font-size:11px;color:#91aab8;line-height:1.8;margin:8px 0}.section-head{display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:12px}.section-head button{font-size:11px}.empty{font-size:12px;text-align:center;color:#86a2b3;padding:30px 10px}.point-row{display:grid;grid-template-columns:22px repeat(3,minmax(0,1fr)) 50px;gap:8px;align-items:end;padding:10px 0;border-bottom:1px dashed #294654}.point-row>b{padding-bottom:9px;font-size:11px;color:#77a9c1}.point-row label{display:flex;flex-direction:column;gap:5px;color:#9cb7c5;font-size:11px}.point-row input{width:100%}.point-row button{font-size:10px;padding:8px}.behavior-row{padding:14px 0;border-top:1px dashed #35505e}.behavior-row .fields{margin-top:12px}.remove{background:transparent;color:#d7a6a0}.legacy-details{font-size:11px;color:#9cb8c8;margin-top:16px;border-top:1px dashed #35505e;padding-top:12px}.legacy-details summary{cursor:pointer}.legacy-details pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:10px;line-height:1.8;color:#8faab9}.asset-details dl{margin:0;font-size:12px;line-height:1.8}.asset-details dt{color:#88a7b8;border-top:1px dashed #35505e;padding-top:12px;margin-top:12px}.asset-details dd{margin:6px 0;overflow-wrap:anywhere}.asset-details dt:first-child{border:0;padding:0;margin:0}.error{font-size:12px;color:#ffd0c5;background:#552c2988;border-radius:6px;padding:10px;line-height:1.8}footer{display:flex;align-items:center;gap:10px;padding:14px 24px 18px;border-top:1px dashed #35505e}footer span{margin-right:auto;color:#8ca8b7;font-size:10px;line-height:1.7;max-width:55%}@media(max-width:680px){header,nav,.body{padding-left:16px;padding-right:16px}.fields{grid-template-columns:1fr;gap:12px}.wide{grid-column:auto}.point-row{gap:5px;grid-template-columns:18px repeat(3,minmax(0,1fr)) 44px}.point-row input{padding:7px 5px}footer{padding:12px 16px;flex-wrap:wrap}footer span{width:100%;max-width:none}}
</style>
