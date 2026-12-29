<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import {
  defaultVehicleDynamics, dynamicsFromReferenceProfile, dynamicsStatusLabel,
  formatDynamicsCurve, formatDynamicsList, parseDynamicsCurve, parseDynamicsList,
  type DynamicsFieldSpec, type ModelingDynamicsSpecs, type VehicleDynamicsConfig,
} from './modeling'
import { loadVehicleDynamics, type VehicleDynamicsProfile } from './vehicleDynamics'

const props = defineProps<{
  specs: ModelingDynamicsSpecs
  modelValue: VehicleDynamicsConfig | null
  geometry: Record<string, number | string>
  editable: boolean
}>()
const emit = defineEmits<{ 'update:modelValue': [value: VehicleDynamicsConfig] }>()
const config = reactive<VehicleDynamicsConfig>(JSON.parse(JSON.stringify(props.modelValue ?? defaultVehicleDynamics())))
const profiles = ref<VehicleDynamicsProfile[]>([])
const profileKey = ref('')
const profileError = ref('')
const groups = ['车身与质心', '气动', '动力与传动', '转向', '轮胎', '制动', '悬架']
let applyingExternal = false
const controller = new AbortController()
onBeforeUnmount(() => controller.abort())

watch(() => props.modelValue, value => {
  const next = JSON.parse(JSON.stringify(value ?? defaultVehicleDynamics()))
  // Keep the reference selector tied to the incoming draft even when its
  // serialised dynamics values happen to equal the current local values.
  // This matters when a new model starts with the same empty configuration.
  profileKey.value = next.referenceProfile
    ? `${next.referenceProfile.resourceId}@${next.referenceProfile.resourceVersion}`
    : ''
  if (JSON.stringify(next) === JSON.stringify(config)) return
  applyingExternal = true
  Object.assign(config, next)
  queueMicrotask(() => { applyingExternal = false })
}, { deep: true })
watch(config, () => {
  if (!applyingExternal && props.editable) emit('update:modelValue', JSON.parse(JSON.stringify(config)))
}, { deep: true })

onMounted(async () => {
  try { const loaded = await loadVehicleDynamics(controller.signal); if (!controller.signal.aborted) profiles.value = loaded }
  catch (cause) { if (!controller.signal.aborted) profileError.value = cause instanceof Error ? cause.message : '参考档案读取失败' }
})

const scalarFields = computed(() => props.specs.fields.filter(field => !field.perWheel))
const wheelFields = computed(() => props.specs.fields.filter(field => field.perWheel))
const selectedCount = computed(() => {
  let count = Object.keys(config.params).filter(key => key !== 'wheels').length
  for (const wheel of config.params.wheels ?? []) count += Object.keys(wheel).length - 1
  return count
})
function fields(group: string) { return scalarFields.value.filter(field => field.group === group) }
function readonly(group: string) { return props.specs.readonlyFields.filter(field => field.group === group) }
function status(field: DynamicsFieldSpec) { return field.versions[config.targetCarlaVersion] ?? 'unsupported' }
function canEdit(field: DynamicsFieldSpec) { return props.editable && status(field) === 'supported' }
function paths(field: DynamicsFieldSpec) {
  return field.kind === 'vector' ? ['x', 'y', 'z'].map(axis => `${field.key}.${axis}`) : [field.key]
}
function vectorKey(path: string) { return scalarFields.value.find(field => field.kind === 'vector' && path.startsWith(field.key + '.'))?.key }
function getPath(path: string): any {
  const vector = vectorKey(path)
  if (vector) return config.params[vector]?.[path.slice(-1)]
  if (path.startsWith('wheels.')) {
    const [, position, field] = path.split('.')
    return config.params.wheels?.find((wheel: any) => wheel.position === position)?.[field!]
  }
  return config.params[path]
}
function hasPath(path: string) { return getPath(path) !== undefined }
function pathEditable(path: string, allowCreate = false) {
  const key = vectorKey(path) ?? path.replace(/^wheels\.(FL|FR|RL|RR)\./, 'wheels.')
  const field = props.specs.fields.find(item => item.key === key)
  // Event handlers can arrive after a checkbox has been cleared (for example
  // from a native input event already queued by the browser). Such an event
  // must not recreate a parameter that the user just removed. Only the
  // explicit enable action may create a missing path.
  return !!field && canEdit(field) && (allowCreate || hasPath(path))
}
function setPath(path: string, value: any, allowCreate = false) {
  if (!pathEditable(path, allowCreate)) return
  const vector = vectorKey(path)
  if (vector) {
    config.params[vector] ??= {}
    config.params[vector][path.slice(-1)] = value
  } else if (path.startsWith('wheels.')) {
    const [, position, field] = path.split('.')
    config.params.wheels ??= []
    let wheel = config.params.wheels.find((row: any) => row.position === position)
    if (!wheel) { wheel = { position }; config.params.wheels.push(wheel) }
    wheel[field!] = value
  } else config.params[path] = value
}
function deletePath(path: string) {
  if (!pathEditable(path)) return
  const vector = vectorKey(path)
  if (vector) {
    delete config.params[vector]?.[path.slice(-1)]
    if (!Object.keys(config.params[vector] ?? {}).length) delete config.params[vector]
  } else if (path.startsWith('wheels.')) {
    const [, position, field] = path.split('.')
    const wheel = config.params.wheels?.find((row: any) => row.position === position)
    if (wheel) delete wheel[field!]
    config.params.wheels = (config.params.wheels ?? []).filter((row: any) => Object.keys(row).length > 1)
    if (!config.params.wheels.length) delete config.params.wheels
  } else delete config.params[path]
}
function toggle(path: string, field: DynamicsFieldSpec, event: Event) {
  if (!canEdit(field)) return
  if (!(event.target as HTMLInputElement).checked) { deletePath(path); return }
  setPath(path, field.kind === 'switch' ? false
    : field.kind === 'curve' || field.kind === 'ratios' ? []
    : path === 'wheels.FL.radiusM' || path.endsWith('.radiusM') ? Number(props.geometry.wheelRadius ?? 0.33)
    : null, true)
}
function textValue(path: string, field: DynamicsFieldSpec) {
  return field.kind === 'curve' ? formatDynamicsCurve(getPath(path)) : formatDynamicsList(getPath(path))
}
function setText(path: string, field: DynamicsFieldSpec, event: Event) {
  if (!canEdit(field)) return
  const text = (event.target as HTMLInputElement).value
  setPath(path, field.kind === 'curve' ? parseDynamicsCurve(text) : parseDynamicsList(text))
}
function setEnum(path: string, field: DynamicsFieldSpec, event: Event) {
  const raw = (event.target as HTMLSelectElement).value
  if (!canEdit(field) || !hasPath(path) || !field.options?.some(option => String(option.value) === raw)) return
  setPath(path, Number(raw))
}
function importProfile() {
  if (!props.editable) return
  const profile = profiles.value.find(row => `${row.resourceId}@${row.resourceVersion}` === profileKey.value)
  if (!profile) return
  Object.assign(config, dynamicsFromReferenceProfile(profile))
}
</script>

<template>
  <section class="dynamics">
    <h2>车辆动力学配置</h2>
    <p class="warn">参数按平台 native-dynamics/2 契约配置并随模型版本冻结。新建模车辆尚无 CARLA 蓝图，当前为“冻结未生效”；导入后须逐字段预检、写入、回读。</p>
    <label>目标 CARLA 版本
      <select v-model="config.targetCarlaVersion" :disabled="!editable">
        <option v-for="version in specs.targetCarlaVersions" :key="version" :value="version">{{ version }}</option>
      </select>
    </label>
    <label>参数来源
      <input v-model="config.source" :disabled="!editable" maxlength="160"
        placeholder="实测档案、厂家资料或工程设计记录" />
    </label>
    <label>参考已有动力学档案（仅复制参数并记录来源，不套用其蓝图）
      <select v-model="profileKey" :disabled="!editable">
        <option value="">不引用</option>
        <option v-for="profile in profiles" :key="`${profile.resourceId}@${profile.resourceVersion}`"
          :value="`${profile.resourceId}@${profile.resourceVersion}`">
          {{ profile.name }} · v{{ profile.resourceVersion }} · {{ profile.blueprintId }}
        </option>
      </select>
    </label>
    <button type="button" :disabled="!editable || !profileKey" @click="importProfile">复制参考档案参数</button>
    <p v-if="profileError" class="muted">参考档案未读取：{{ profileError }}；仍可手工配置。</p>
    <p v-if="config.referenceProfile" class="muted">
      已引用 {{ config.referenceProfile.resourceId }} v{{ config.referenceProfile.resourceVersion }}
      （{{ config.referenceProfile.blueprintId }}），仅作参数来源。
    </p>
    <p class="muted">已显式配置 {{ selectedCount }} 项；未勾选项不写默认值。几何：轴距 {{ geometry.wheelbase }}m、轮距 {{ geometry.track }}m、轮半径 {{ geometry.wheelRadius }}m。</p>

    <details v-for="group in groups" :key="group" :open="group === '车身与质心'">
      <summary>{{ group }}</summary>
      <div v-for="field in fields(group)" :key="field.key" class="field-block">
        <div class="field-title"><b>{{ field.labelZh }}</b><span>{{ field.unit }}</span>
          <em>{{ dynamicsStatusLabel(status(field)) }}</em></div>
        <div v-for="path in paths(field)" :key="path" class="field">
          <label class="enable">
            <input type="checkbox" :checked="hasPath(path)"
              :disabled="!canEdit(field)" @change="toggle(path, field, $event)" />
            {{ field.kind === 'vector' ? `${path.slice(-1).toUpperCase()} 轴` : '写入' }}
          </label>
          <select v-if="field.kind === 'switch'" :value="String(getPath(path) ?? false)"
            :disabled="!canEdit(field) || !hasPath(path)"
            @change="setPath(path, ($event.target as HTMLSelectElement).value === 'true')">
            <option value="false">否</option><option value="true">是</option>
          </select>
          <select v-else-if="field.kind === 'enum'" :aria-label="field.labelZh" :value="getPath(path) ?? ''"
            :disabled="!canEdit(field) || !hasPath(path)" @change="setEnum(path, field, $event)">
            <option value="" disabled>请选择</option>
            <option v-for="option in field.options" :key="option.value" :value="option.value">{{ option.value }} · {{ option.labelZh }}</option>
          </select>
          <input v-else-if="field.kind === 'curve' || field.kind === 'ratios'" type="text"
            :value="textValue(path, field)" :disabled="!canEdit(field) || !hasPath(path)"
            :placeholder="field.kind === 'curve' ? '0,100; 1000,200' : '3.5, 2.1, 1.4'"
            @change="setText(path, field, $event)" />
          <input v-else type="number" step="any" :value="getPath(path) ?? ''"
            :aria-label="`${field.labelZh}${field.kind === 'vector' ? ' ' + path.slice(-1).toUpperCase() + ' 轴' : ''}`"
            :disabled="!canEdit(field) || !hasPath(path)"
            @change="setPath(path, ($event.target as HTMLInputElement).value.trim() === '' ? null : Number(($event.target as HTMLInputElement).value))" />
        </div>
        <p v-if="field.detail" class="muted">{{ field.detail }}</p>
      </div>

      <template v-if="['轮胎', '制动', '转向', '动力与传动'].includes(group)">
        <details v-for="position in specs.wheelPositions" :key="position.key" class="wheel">
          <summary>{{ position.labelZh }}</summary>
          <div v-for="field in wheelFields.filter(row => row.group === group)" :key="field.key" class="field-block">
            <div class="field-title"><b>{{ field.labelZh }}</b><span>{{ field.unit }}</span>
              <em>{{ dynamicsStatusLabel(status(field)) }}</em></div>
            <div class="field">
              <label class="enable">
                <input type="checkbox" :checked="hasPath(`wheels.${position.key}.${field.key.slice(7)}`)"
                  :disabled="!canEdit(field)"
                  @change="toggle(`wheels.${position.key}.${field.key.slice(7)}`, field, $event)" />写入
              </label>
              <select v-if="field.kind === 'switch'"
                :value="String(getPath(`wheels.${position.key}.${field.key.slice(7)}`) ?? false)"
                :disabled="!canEdit(field) || !hasPath(`wheels.${position.key}.${field.key.slice(7)}`)"
                @change="setPath(`wheels.${position.key}.${field.key.slice(7)}`, ($event.target as HTMLSelectElement).value === 'true')">
                <option value="false">否</option><option value="true">是</option>
              </select>
              <input v-else type="number" step="any"
                :value="getPath(`wheels.${position.key}.${field.key.slice(7)}`) ?? ''"
                :disabled="!canEdit(field) || !hasPath(`wheels.${position.key}.${field.key.slice(7)}`)"
                @change="setPath(`wheels.${position.key}.${field.key.slice(7)}`, ($event.target as HTMLInputElement).value.trim() === '' ? null : Number(($event.target as HTMLInputElement).value))" />
            </div>
          </div>
        </details>
      </template>

      <div v-for="field in readonly(group)" :key="field.key" class="readonly">
        <b>{{ field.labelZh }}</b><span>{{ field.unit }}</span>
        <em>{{ dynamicsStatusLabel(field.status) }}</em>
        <p>{{ field.detail }}</p>
      </div>
    </details>
    <p class="muted">{{ specs.note }}</p>
  </section>
</template>

<style scoped>
.dynamics { display:flex; flex-direction:column; gap:10px; border-top:1px solid #334155; padding-top:6px; }
.dynamics h2 { font-size:14px; color:#94a3b8; margin:8px 0 0; }
label { display:flex; flex-direction:column; gap:5px; font-size:13px; color:#cbd5e1; }
input, select { background:#1e293b; color:#f8fafc; border:1px solid #334155; border-radius:6px; padding:7px 9px; min-width:0; }
button { background:#1e293b; color:#f8fafc; border:1px solid #334155; border-radius:6px; padding:8px 12px; cursor:pointer; }
button:disabled, input:disabled, select:disabled { opacity:.45; cursor:not-allowed; }
.warn { color:#fbbf24; font-size:12px; line-height:1.7; margin:0; }
.muted { color:#94a3b8; font-size:12px; line-height:1.6; margin:0; }
details { border-top:1px solid #263449; padding:9px 0; }
summary { cursor:pointer; color:#e2e8f0; font-size:13px; }
.wheel { margin-left:10px; }
.field-block { padding:9px 0; border-bottom:1px dashed #263449; }
.field-title { display:flex; gap:8px; align-items:baseline; font-size:12px; }
.field-title span { color:#94a3b8; } .field-title em { margin-left:auto; color:#38bdf8; font-style:normal; font-size:11px; text-align:right; }
.field { display:grid; grid-template-columns:92px 1fr; gap:8px; align-items:center; margin-top:7px; }
.enable { flex-direction:row; align-items:center; }
.readonly { padding:9px 0; border-bottom:1px dashed #263449; font-size:12px; }
.readonly span { color:#94a3b8; margin-left:8px; } .readonly em { float:right; color:#f59e0b; font-style:normal; }
.readonly p { color:#94a3b8; line-height:1.6; margin:5px 0 0; clear:both; }
</style>
