<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ActorAssetRecord } from './assetTypes'
import type { RoadPreviewData } from './roads'
import { scriptTemplates, type ScriptTemplate } from './sceneScript'
import { buildScriptTemplate } from './sceneScriptTemplates'
const props = defineProps<{ assets: readonly ActorAssetRecord[]; road: RoadPreviewData | null; duration: number; template: ScriptTemplate; hasActors: boolean }>()
const emit = defineEmits<{ close: []; install: [result: ReturnType<typeof buildScriptTemplate>] }>()
const ego = ref(''), vehicle = ref(''), person = ref(''), signal = ref(''), confirmed = ref(false), error = ref('')
const available = computed(() => props.assets.filter(a => a.available && a.status !== 'retired' && a.frameDeclaration && a.placementReady !== false))
const key = (a: ActorAssetRecord) => `${a.assetId}@${a.version}`
const get = (k: string) => available.value.find(a => key(a) === k)
const needsVehicle = computed(() => ['overtaking', 'red-light-stop', 'cut-in'].includes(props.template))
const reason = computed(() => !props.road ? '请关闭此窗口，先在左侧选择或制作真实道路。' : !ego.value ? '请选择主车的精确资产版本。' : needsVehicle.value && !vehicle.value ? '请选择参与车，可明确选择与主车相同的资产版本。' : props.template === 'red-light-stop' && !signal.value ? '请选择真实交通灯资产。' : props.template === 'pedestrian-crossing' && !person.value ? '请选择真实行人资产。' : props.hasActors && !confirmed.value ? '应用模板会替换当前参与者和剧本；请先确认。可整体撤销。' : '')
function apply() {
  try {
    error.value = ''
    const selected = get(ego.value)
    if (!selected || !props.road || reason.value) throw new Error(reason.value || '主车资产不存在')
    emit('install', buildScriptTemplate(props.template, props.road, { ego: selected, ...(needsVehicle.value ? { vehicle: get(vehicle.value) } : {}), ...(props.template === 'red-light-stop' ? { signal: get(signal.value) } : {}), ...(props.template === 'pedestrian-crossing' ? { person: get(person.value) } : {}) }, props.duration))
  } catch (e) { error.value = e instanceof Error ? e.message : '模板未应用' }
}
</script>
<template>
  <div class="scrim" @keydown.esc="emit('close')"><section role="dialog" aria-modal="true" aria-labelledby="template-title">
    <h2 id="template-title">{{ scriptTemplates[template] }}剧本</h2>
    <p>从当前真实道路车道采样初始位置与路线。模板参数是可编辑设计值；主车驾驶动作由被测算法决定。</p>
    <label>被测主车<select v-model="ego"><option value="">选择精确资产版本</option><option v-for="a in available.filter(a=>a.kind==='vehicle')" :key="key(a)" :value="key(a)">{{ a.name }} · v{{ a.version }} · {{ a.assetId }}</option></select></label>
    <label v-if="needsVehicle">参与车辆<select v-model="vehicle"><option value="">选择精确资产版本</option><option v-for="a in available.filter(a=>a.kind==='vehicle')" :key="key(a)" :value="key(a)">{{ a.name }} · v{{ a.version }} · {{ a.assetId }}</option></select></label>
    <label v-if="template==='red-light-stop'">交通灯<select v-model="signal"><option value="">选择精确资产版本</option><option v-for="a in available.filter(a=>a.kind==='traffic-light')" :key="key(a)" :value="key(a)">{{ a.name }} · v{{ a.version }}</option></select></label>
    <label v-if="template==='pedestrian-crossing'">行人<select v-model="person"><option value="">选择精确资产版本</option><option v-for="a in available.filter(a=>a.kind==='pedestrian')" :key="key(a)" :value="key(a)">{{ a.name }} · v{{ a.version }}</option></select></label>
    <label v-if="hasActors" class="check"><input type="checkbox" v-model="confirmed"/>替换当前参与者与剧本（可整体撤销）</label>
    <p v-if="reason" class="warning">{{ reason }}</p><p v-if="error" role="alert" class="warning">{{ error }}</p>
    <footer><button @click="emit('close')">取消</button><button :disabled="!!reason" @click="apply">从真实道路建立剧本</button></footer>
  </section></div>
</template>
<style scoped>
.scrim{position:fixed;inset:0;background:#0b1120bb;z-index:80;display:grid;place-items:center}section{width:540px;max-width:90vw;max-height:85vh;overflow:auto;padding:24px;background:#111827;border:1px solid #334155;border-radius:8px;color:#f8fafc}h2{font-size:18px;margin:0}p{font-size:12px;color:#94a3b8;line-height:1.8}label{display:flex;flex-direction:column;gap:7px;margin:15px 0;font-size:12px}select,button{font:inherit;color:#f8fafc;background:#1e293b;border:1px solid #334155;border-radius:4px;padding:9px;min-width:0}.check{flex-direction:row;align-items:center}.warning{color:#fbbf24}footer{display:flex;justify-content:flex-end;gap:10px;margin-top:20px}button{cursor:pointer}button:disabled{opacity:.45;cursor:default}
</style>
