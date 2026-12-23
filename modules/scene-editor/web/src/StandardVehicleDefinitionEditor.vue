<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { createStandardVehicleDraft, parseStandardVehicleJson, serializeStandardVehicleDraft } from './standardVehicleDefinition'
import type { StandardVehicleDefinition } from './assetTypes'

const props = defineProps<{ modelValue?: StandardVehicleDefinition; modelSha256: string; disabled?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: StandardVehicleDefinition | undefined] }>()
const enabled = ref(!!props.modelValue), draft = ref(createStandardVehicleDraft(props.modelValue)), error = ref(''), message = ref('')
const importInput = ref<HTMLInputElement>(), importing = ref(false)
let importRevision = 0, closed = false
const mismatch = computed(() => !!draft.value.modelSha256 && draft.value.modelSha256 !== props.modelSha256)
const categories = { car: '乘用车', van: '厢式车', truck: '货车', trailer: '挂车', semitrailer: '半挂车', bus: '客车', motorbike: '摩托车', bicycle: '自行车', train: '列车', tram: '有轨电车' }
const sourceKinds = { design: '工程设计记录', measured: '测量记录', manufacturer: '制造商资料', 'native-readback': '原生回读证据', 'blender-report': 'Blender 制作报告' }
const axes = ['x', 'y', 'z'] as const
const dimensions = { lengthM: '长度', widthM: '宽度', heightM: '高度' }
const axleFields = { positionX: { label: '纵向位置 X', unit: '米', min: -1000, max: 1000 }, positionZ: { label: '高度位置 Z', unit: '米', min: -1000, max: 1000 }, trackWidth: { label: '轮距', unit: '米', min: 0, max: 20 }, wheelDiameter: { label: '轮径', unit: '米', min: 0, max: 10 }, maxSteeringRad: { label: '最大转向角', unit: '弧度', min: 0, max: Math.PI } }
const performanceFields = { maxSpeedMps: { label: '最高速度', unit: '米/秒', max: 1000 }, maxAccelerationMps2: { label: '最大加速度', unit: '米/秒²', max: 100 }, maxDecelerationMps2: { label: '最大减速度幅值', unit: '米/秒²', max: 100 } }
const sourceGroups = { coordinates: '坐标与模型变换', boundingBox: '标准包围盒', axles: '前后轴定义', performance: '性能上限' }
function bindCurrent() {
  error.value = ''; message.value = ''
  if (!/^[a-f0-9]{64}$/.test(props.modelSha256)) { error.value = '请先读取实际 GLB 原件，取得可核对的文件摘要'; return }
  if (mismatch.value && !window.confirm('当前模型已更换。请先重新核对坐标、包围盒、轮轴和性能来源；确认将这份定义绑定到当前原件？')) return
  draft.value.modelSha256 = props.modelSha256
  message.value = '已明确绑定当前 GLB 摘要。请填写并核对这份原件对应的全部定义和来源。'
}
function serialize(): StandardVehicleDefinition | undefined {
  error.value = ''
  if (importing.value) { error.value = '标准车辆定义正在读取，请完成后再继续'; throw new Error(error.value) }
  if (!enabled.value) { emit('update:modelValue', undefined); return undefined }
  try {
    const value = serializeStandardVehicleDraft(draft.value, props.modelSha256)
    emit('update:modelValue', value); return value
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '标准车辆定义尚未完整'; throw cause }
}
async function importJson(event: Event) {
  const input = event.target as HTMLInputElement, file = input.files?.[0]; input.value = ''
  if (!file || props.disabled) return
  error.value = ''; message.value = ''; importing.value = true
  const revision = ++importRevision, sourceSha256 = props.modelSha256
  try {
    if (file.size > 64 * 1024) throw new Error('标准车辆定义 JSON 不能超过 64 KiB')
    const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
    if (closed || revision !== importRevision) return
    if (sourceSha256 !== props.modelSha256) throw new Error('读取期间模型原件已变化，请重新选择对应定义文件')
    const value = parseStandardVehicleJson(text, sourceSha256)
    draft.value = createStandardVehicleDraft(value); enabled.value = true
    message.value = '登记定义已导入并通过字段及原件摘要校验，请核对各组来源后保存车辆。'
  } catch (cause) { if (!closed && revision === importRevision) error.value = cause instanceof Error ? cause.message : '定义文件读取失败，原有输入保持不变' }
  finally { if (!closed && revision === importRevision) importing.value = false }
}
watch(() => props.modelValue, value => { if (value) { enabled.value = true; draft.value = createStandardVehicleDraft(value) } })
onBeforeUnmount(() => { closed = true; importRevision++ })
defineExpose({ serialize })
</script>
<template>
  <section class="standard-editor" aria-label="标准车辆定义">
    <header><div><h4>OpenSCENARIO 1.0 车辆定义</h4><p>标准导出需要完整的结构与性能定义。数值由你提供并注明来源，不从外观、初速或车型名称猜测。</p></div><label class="enable"><input v-model="enabled" type="checkbox" :disabled="disabled || importing"/>填写标准定义</label></header>
    <p v-if="!enabled" class="hint">当前未登记标准定义，可继续创建车辆资产；完整标准场景导出将明确阻断。已有动力学档案保持原样。</p>
    <div v-else class="definition-form"><fieldset :disabled="disabled || importing"><div class="binding"><div><span>对应模型原件</span><code>{{ draft.modelSha256 || '尚未绑定' }}</code></div><button type="button" @click="bindCurrent">{{ mismatch ? '核对并重新绑定当前原件' : draft.modelSha256 ? '确认当前原件绑定' : '绑定当前原件' }}</button></div><p v-if="mismatch" class="error" role="alert">定义绑定的摘要与当前 GLB 不同。旧定义没有自动改绑，请审核新模型后明确重新绑定。</p>
      <div class="section-title">类别与车辆参考系</div><div class="two"><label>标准车辆类别<select v-model="draft.vehicleCategory" aria-label="标准车辆类别"><option disabled value="">请选择实际类别</option><option v-for="(label,key) in categories" :key="key" :value="key">{{ label }} · {{ key }}</option></select></label><label>参考原点说明<input v-model="draft.origin" maxlength="256" placeholder="填写与模型制作记录一致的车辆参考原点"/></label></div><p class="frame">米制 · 右手系 · +X 向前 · +Y 向左 · +Z 向上</p>
      <div class="section-title">模型到车辆参考系的变换</div><p class="hint">固定轴依次绕 X、Y、Z 旋转，再施加车辆系平移。没有旋转或平移也须明确输入 0。页面不会移动模型后声称已校准。</p><div class="triple"><label v-for="axis in axes" :key="'t'+axis">模型平移 {{ axis.toUpperCase() }}（米）<input v-model.number="draft.translationM[axis]" type="number" step="any" min="-1000000" max="1000000"/></label><label v-for="axis in axes" :key="'r'+axis">模型旋转 {{ axis.toUpperCase() }}（度）<input v-model.number="draft.rotationDeg[axis]" type="number" step="any" min="-180" max="180"/></label></div>
      <div class="section-title">标准包围盒</div><p class="hint">这里描述车辆参考系中的标准包围盒，与碰撞体声明分别保存。请依据模型测量或审核报告填写。</p><div class="triple"><label v-for="(label,key) in dimensions" :key="key">标准包围盒{{ label }}（米）<input v-model.number="draft.boundingBox.dimensions[key]" type="number" step="any" min="0" max="1000"/></label><label v-for="axis in axes" :key="axis">标准包围盒中心 {{ axis.toUpperCase() }}（米）<input v-model.number="draft.boundingBox.center[axis]" type="number" step="any" min="-1000000" max="1000000"/></label></div>
      <div class="section-title">前后轴结构</div><p class="hint">前轴 X 必须大于后轴 X。轴位均相对同一车辆参考原点，轮径和轮距为米，最大转角为弧度。制作试转角不能代替最大转角。</p><div class="axle-columns"><section v-for="(label,axle) in {front:'前轴',rear:'后轴'}" :key="axle" class="axle"><h5>{{ label }}</h5><label v-for="(field,key) in axleFields" :key="key">{{ label }}{{ field.label }}（{{ field.unit }}）<input v-model.number="draft.axles[axle][key]" type="number" step="any" :min="field.min" :max="field.max"/></label></section></div>
      <div class="section-title">性能上限</div><p class="hint">填写工程设计、测量或厂家资料中的明确上限及适用条件。不会以质量、扭矩或初始车速代算。</p><div class="triple"><label v-for="(field,key) in performanceFields" :key="key">{{ field.label }}（{{ field.unit }}）<input v-model.number="draft.performance[key]" type="number" step="any" min="0" :max="field.max"/></label></div>
      <div class="section-title">依据与可追溯来源</div><details v-for="(label,key) in sourceGroups" :key="key" open class="source"><summary>{{ label }}来源</summary><div class="two"><label>{{ label }}来源类型<select v-model="draft.sources[key].kind" :aria-label="`${label}来源类型`"><option disabled value="">请选择来源类型</option><option v-for="(name,id) in sourceKinds" :key="id" :value="id">{{ name }}</option></select></label><label>{{ label }}依据<input v-model="draft.sources[key].reference" maxlength="256" placeholder="可复核的文档、工况或报告编号"/></label><label class="wide">{{ label }}来源 SHA-256（可选）<input v-model="draft.sources[key].sourceSha256" maxlength="64" spellcheck="false" placeholder="有来源文件摘要时填写，留空不生成"/></label></div></details>
      <div class="assist"><input ref="importInput" type="file" accept=".json,application/json" hidden @change="importJson"/><button type="button" @click="importInput?.click()">{{ importing ? '读取定义中…' : '从登记 JSON 导入（辅助）' }}</button><span>完整定义会在下一步或保存时校验，未完成输入不会变成保存值。</span></div>
    </fieldset></div><p v-if="error" class="error" role="alert">{{ error }}</p><p v-if="message" class="hint" role="status">{{ message }}</p>
  </section>
</template>
<style scoped>
.standard-editor{margin-top:20px;border:1px solid #33566c;border-radius:9px;padding:15px;background:#0d2535;font-size:12px;color:#c3d7e4}.standard-editor header{display:flex;align-items:flex-start;justify-content:space-between;gap:14px}.standard-editor h4{font-size:14px;font-weight:500;margin:0 0 8px}.standard-editor header p{font-size:11px;line-height:1.8;margin:0;color:#91aebe}.enable{display:flex;align-items:center;gap:7px;white-space:nowrap;font-size:11px}.enable input{width:14px;height:14px;accent-color:#2c9acb}fieldset{border:0;padding:0;margin:0;min-width:0}button,input,select{box-sizing:border-box;min-width:0;font:inherit;font-size:11px;border:1px solid #3c5d72;border-radius:6px;background:#19394e;color:#e5f0f7;padding:8px}button{cursor:pointer}button:disabled,input:disabled,select:disabled{opacity:.45;cursor:default}.binding{display:flex;align-items:center;gap:12px;margin-top:15px;padding:12px;background:#153246;border-radius:7px}.binding>div{flex:1;min-width:0}.binding span{display:block;font-size:10px;color:#93aebe}.binding code{display:block;overflow-wrap:anywhere;font-family:ui-monospace,monospace;font-size:10px;line-height:1.7;margin-top:4px;color:#c6dce9}.binding button{font-size:10px;max-width:150px;white-space:normal}.section-title{font-size:13px;color:#d2e5ef;padding-top:16px;margin:18px 0 12px;border-top:1px solid #2b4a5e}.two{display:grid;grid-template-columns:1fr 1fr;gap:12px 16px}.triple{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px 10px}.two label,.triple label,.axle label{display:flex;flex-direction:column;gap:7px;font-size:10px;color:#a9c5d6;line-height:1.5}.two input,.two select,.triple input,.axle input{width:100%}.wide{grid-column:1/-1}.frame{font-size:10px;color:#7fb8d6;background:#15374c;border-radius:5px;padding:9px;margin:12px 0 0}.hint{font-size:10px;line-height:1.8;color:#90acbe;margin:10px 0}.error{color:#ffc4b1;font-size:11px;line-height:1.8;overflow-wrap:anywhere}.axle-columns{display:grid;grid-template-columns:1fr 1fr;gap:13px}.axle{background:#122e40;border:1px solid #2f5168;border-radius:7px;padding:12px}.axle h5{font-size:12px;font-weight:500;color:#c8e0ed;margin:0 0 12px}.axle label+label{margin-top:10px}.source{margin:10px 0;border:1px solid #2d4d61;border-radius:6px;padding:11px}.source summary{cursor:pointer;color:#b7d3e3;font-size:11px}.source[open] summary{margin-bottom:12px}.assist{display:flex;align-items:center;gap:12px;margin-top:16px;flex-wrap:wrap}.assist span{font-size:10px;color:#8caabb;line-height:1.7;flex:1;min-width:160px}@media(max-width:680px){.standard-editor header{flex-direction:column}.triple{grid-template-columns:1fr 1fr}.two{grid-template-columns:1fr}.wide{grid-column:auto}.binding{align-items:flex-start;flex-direction:column}.binding button{max-width:none}.axle-columns{gap:8px}.axle{padding:9px}.axle label{font-size:10px}}
</style>
