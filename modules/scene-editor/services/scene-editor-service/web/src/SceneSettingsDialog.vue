<script lang="ts">
import type { SceneFields } from './sceneComposer'
import type { FrictionSegment } from './roads'
export interface SceneSettingsApply { fields: SceneFields; friction?: { roadMu: number; segments: FrictionSegment[] } }
</script>
<script setup lang="ts">
import { computed, onMounted, ref, toRaw } from 'vue'
import { cloneSceneValue, type SceneEnvironment, type SceneRoadReference } from './sceneComposer'
import SceneEnvironmentFields, { environmentFieldLabel, type SceneEnvironmentDraft } from './SceneEnvironmentFields.vue'
import { normalizeEnvironment, SceneValidationError } from './sceneDocument'
const props = defineProps<{ value: { name?: string; description?: string; environment?: SceneEnvironment; durationS?: number }; road: SceneRoadReference | null; roadIds: readonly string[]; readonly?: boolean; busy?: boolean; error?: string }>()
const emit = defineEmits<{ close: []; apply: [value: SceneSettingsApply] }>()
const draft = ref(cloneSceneValue(props.value)), roadMu = ref(props.road?.roadMu), segments = ref<FrictionSegment[]>(cloneSceneValue(props.road?.segments ?? [])), tab = ref<'environment' | 'friction' | 'scene'>('environment'), host = ref<HTMLElement>()
const environment = ref<SceneEnvironmentDraft>(cloneSceneValue(props.value.environment ?? {})), environmentError = ref('')
const weather = { clear: '晴朗', cloudy: '多云', rain: '降雨', snow: '降雪', fog: '雾', dust: '沙尘', night: '夜间', dawn: '黎明', dusk: '黄昏' }
const times = { day: '白天', night: '夜间', dawn: '黎明', dusk: '黄昏', morning: '上午', afternoon: '下午', evening: '傍晚' }, roadStates = { dry: '干燥', wet: '潮湿', 'standing-water': '积水', 'snow-covered': '积雪', icy: '结冰' }, lighting = { day: '日间', dusk: '黄昏', night: '夜间' }
const frictionDirty = computed(() => props.road && (roadMu.value !== props.road.roadMu || JSON.stringify(segments.value) !== JSON.stringify(props.road.segments)))
function optional(key: 'clockTime' | 'rain' | 'snow' | 'fog') { if ((environment.value[key] as unknown) === '') delete environment.value[key] }
function addSegment() { if (props.road && roadMu.value !== undefined) segments.value.push({ roadId: '', startM: 0, endM: 0, roadMu: roadMu.value }) }
function apply() {
  if (props.readonly || props.busy) return
  environmentError.value = ''
  let value = cloneSceneValue(environment.value) as SceneEnvironment
  if (environment.value.openScenario || environment.value.nativeWeather) {
    try { value = normalizeEnvironment(environment.value) }
    catch (cause) {
      environmentError.value = cause instanceof SceneValidationError
        ? cause.issues.map(issue => `${environmentFieldLabel(issue.field)}：${issue.message}`).join('；')
        : '环境资料无效，请检查已填写的参数'
      tab.value = 'environment'
      return
    }
  }
  emit('apply', { fields: { ...structuredClone(toRaw(draft.value)), environment: value }, ...(frictionDirty.value ? { friction: { roadMu: roadMu.value as number, segments: structuredClone(toRaw(segments.value)) } } : {}) })
}
function keydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && !props.busy) { event.preventDefault(); emit('close'); return }
  if (event.key !== 'Tab') return
  const nodes = [...host.value!.querySelectorAll<HTMLElement>('button,input,select,textarea,summary')].filter(node => !node.matches(':disabled') && node.getClientRects().length), first = nodes[0], last = nodes[nodes.length - 1]
  if (event.shiftKey && (document.activeElement === first || document.activeElement === host.value)) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && (document.activeElement === last || document.activeElement === host.value)) { event.preventDefault(); first?.focus() }
}
onMounted(() => host.value?.focus())
</script>
<template>
  <div class="settings-scrim"><section ref="host" class="settings-dialog" role="dialog" aria-modal="true" aria-labelledby="settings-title" tabindex="-1" @keydown="keydown"><header><div><h2 id="settings-title">场景与环境</h2><p>设置天气与时长；标准导出和原生运行参数分别填写。</p></div><button @click="emit('close')" :disabled="busy" aria-label="关闭场景设置">×</button></header><nav><button v-for="(label,key) in {environment:'天气与光照',friction:'路面材料',scene:'场景资料'}" :key="key" :class="{active:tab===key}" @click="tab=key">{{ label }}</button></nav>
    <div class="body"><fieldset :disabled="readonly || busy">
      <section v-if="tab==='environment'" class="fields"><label>天气<select v-model="environment.weather"><option :value="undefined" disabled>未提供，请明确选择</option><option v-for="(label,key) in weather" :key="key" :value="key">{{ label }}</option></select></label><label>时段<select v-model="environment.timeOfDay"><option :value="undefined">未设置</option><option v-for="(label,key) in times" :key="key" :value="key">{{ label }}</option></select></label><label>时刻（24小时）<input v-model="environment.clockTime" type="time" @change="optional('clockTime')"/></label><label>照明<select v-model="environment.lighting"><option :value="undefined">未设置</option><option v-for="(label,key) in lighting" :key="key" :value="key">{{ label }}</option></select></label><label>降雨强度（0–1）<input v-model.number="environment.rain" type="number" min="0" max="1" step="any" @change="optional('rain')"/></label><label>降雪强度（0–1）<input v-model.number="environment.snow" type="number" min="0" max="1" step="any" @change="optional('snow')"/></label><label>雾强度（0–1）<input v-model.number="environment.fog" type="number" min="0" max="1" step="any" @change="optional('fog')"/></label><label>路面状态<select v-model="environment.roadState"><option :value="undefined">未设置</option><option v-for="(label,key) in roadStates" :key="key" :value="key">{{ label }}</option></select></label><SceneEnvironmentFields v-model="environment" :disabled="readonly || busy" @update:model-value="environmentError=''"/><p class="note full">此处填写场景环境资料。保存参数后，仍须通过正式运行的下发与回读核验。</p></section>
      <section v-else-if="tab==='friction'"><p v-if="!road" class="empty">请先选择并核验已保存道路，未绑定时不猜测摩擦系数。</p><template v-else><label class="horizontal">全局路面 μ<input v-model.number="roadMu" type="number" min="0.1" max="0.9" step="any"/></label><p class="note">μ 范围 0.1–0.9。修改全局或分段材料后，先保存新原件并独立读回；旧原件和历史场景保持不变。</p><div class="section-head"><b>按道路里程分段</b><button @click="addSegment" :disabled="readonly || busy || segments.length>=4096 || !roadIds.length">添加分段</button></div><p v-if="!segments.length" class="note">未设置分段，使用原件中核验的全局材料。</p><div v-for="(segment,index) in segments" :key="index" class="segment"><label>道路<select v-model="segment.roadId"><option value="" disabled>选择真实道路</option><option v-if="segment.roadId&&!roadIds.includes(segment.roadId)" :value="segment.roadId">{{ segment.roadId }}（几何未读取）</option><option v-for="id in roadIds" :key="id" :value="id">道路 {{ id }}</option></select></label><label>起点（米）<input v-model.number="segment.startM" type="number" min="0" step="any"/></label><label>终点（米）<input v-model.number="segment.endM" type="number" min="0" step="any"/></label><label>路面 μ<input v-model.number="segment.roadMu" type="number" min="0.1" max="0.9" step="any"/></label><button @click="segments.splice(index,1)" aria-label="删除摩擦分段">删除</button></div><p class="note" v-if="road.source==='opendrive'">原道路摘要：{{ road.fileSha256 }}</p><p class="note" v-else>内置地图材料必须通过相应服务验证，不能用元数据假装已修改地图。</p></template></section>
      <section v-else class="fields"><label class="full">场景名称<input v-model="draft.name" maxlength="256"/></label><label>场景时长（秒）<input v-model.number="draft.durationS" type="number" min="0" max="86400" step="any"/></label><label class="full">场景说明<textarea v-model="draft.description" rows="4" maxlength="4096"/></label></section>
    </fieldset><p v-if="environmentError || error" class="error" role="alert">{{ environmentError || error }}</p></div><footer><span>{{ busy?'正在核验并保存派生道路，请勿重复提交。':readonly?'当前版本只读，不能修改原件或环境。':'全部修改应用为一次可撤销事务。' }}</span><button @click="emit('close')" :disabled="busy">{{ readonly?'关闭':'取消' }}</button><button v-if="!readonly" class="primary" @click="apply" :disabled="busy">{{ busy?'处理中…':'应用设置' }}</button></footer></section></div>
</template>
<style scoped>
.settings-scrim{position:fixed;inset:0;z-index:70;display:flex;align-items:center;justify-content:center;background:#07111d88}.settings-dialog{width:820px;max-width:calc(100vw - 32px);max-height:calc(100vh - 48px);display:flex;flex-direction:column;border-radius:14px;background:#10212af5;backdrop-filter:blur(18px);color:#e1eef5;box-shadow:0 20px 75px #0005}header{display:flex;justify-content:space-between;align-items:flex-start;padding:20px 24px 12px;gap:12px}header h2{font-size:18px;margin:0}header p{font-size:12px;color:#93adbc;margin:8px 0 0}header>button{background:transparent;font-size:21px;padding:0 3px}button,input,select,textarea{font:inherit;font-size:12px;min-width:0;box-sizing:border-box;background:#244152;color:#dfeef6;border:0;border-radius:6px;padding:8px 11px}button{cursor:pointer}button:disabled{opacity:.45;cursor:default}.primary{background:#247bbb}nav{display:flex;gap:6px;padding:0 24px 12px;border-bottom:1px dashed #35505e}nav button{background:transparent;color:#92adbd}nav .active{background:#24485e;color:#e7f3fa}.body{padding:18px 24px;overflow:auto;min-height:0}fieldset{border:0;padding:0;margin:0;min-width:0}.fields{display:grid;grid-template-columns:1fr 1fr;gap:14px 24px}label{display:flex;flex-direction:column;gap:7px;font-size:11px;color:#a3bccb}label input,label select,label textarea{width:100%;background:#1b3342;border:1px solid #3a5666}.full{grid-column:1/-1}.note{font-size:11px;line-height:1.8;color:#8faab9;overflow-wrap:anywhere}.horizontal{flex-direction:row;align-items:center;gap:15px}.horizontal input{width:120px}.section-head{display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:12px;margin:18px 0 10px}.segment{display:grid;grid-template-columns:minmax(130px,1.4fr) repeat(3,minmax(0,1fr)) 48px;gap:8px;padding:12px 0;border-top:1px dashed #35505e;align-items:end}.segment button{font-size:10px;padding:8px 5px}.segment input{padding:8px}.empty{padding:24px;text-align:center;color:#8faaba;font-size:12px;line-height:1.8}.error{font-size:12px;line-height:1.8;padding:10px;border-radius:6px;color:#ffd0c5;background:#552c2988}footer{display:flex;align-items:center;gap:10px;padding:14px 24px 18px;border-top:1px dashed #35505e}footer span{margin-right:auto;max-width:55%;font-size:10px;line-height:1.7;color:#8da9b8}@media(max-width:680px){header,nav,.body{padding-left:16px;padding-right:16px}.fields{grid-template-columns:1fr}.full{grid-column:auto}.segment{grid-template-columns:1fr 1fr}.segment>label:first-child{grid-column:1/-1}.segment>button{justify-self:end}footer{padding:12px 16px;flex-wrap:wrap}footer span{max-width:none;width:100%}}
</style>
