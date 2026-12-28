<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { assetKindLabels, getAssetVersion, type ActorAssetRecord, type ActorKind } from './assetTypes'
import type { SceneActor } from './sceneComposer'
import { writeActorDrag } from './actorDragTransfer'
import NativeAssetChoice from './NativeAssetChoice.vue'
import type { NativeAssetCatalog, NativeAssetRef } from './nativeAssets'
const props = withDefaults(defineProps<{ assets: readonly ActorAssetRecord[]; title?: string; role?: SceneActor['role']; loading?: boolean; error?: string; inline?: boolean; disabled?: boolean; nativeDisabled?: boolean }>(), { inline: false, disabled: false })
const emit = defineEmits<{ close: []; refresh: []; choose: [value: { asset: ActorAssetRecord; role: SceneActor['role'] }]; native: [value: { catalog: NativeAssetCatalog; asset: NativeAssetRef; role: SceneActor['role']; spawnIndex: number }] }>()
const origin = ref('registered')
const role = ref<SceneActor['role'] | ''>(props.role ?? ''), kind = ref<ActorKind | ''>(''), query = ref(''), selected = shallowRef<ActorAssetRecord | null>(null), version = ref<number>(), busy = ref(false), localError = ref('')
const filtered = computed(() => props.assets.filter(asset => (!kind.value || asset.kind === kind.value) && `${asset.name} ${asset.assetId}`.toLowerCase().includes(query.value.toLowerCase())))
const roles = { ego: '主车', traffic: '交通参与者', static: '静态对象' }
const roleChoices = computed(() => props.inline || kind.value === 'vehicle' ? { ego: roles.ego, traffic: roles.traffic }
  : kind.value === 'pedestrian' || kind.value === 'cyclist' ? { traffic: roles.traffic }
  : kind.value ? { static: roles.static } : roles)
let controller = new AbortController(), revision = 0, closed = false
const ready = (asset: ActorAssetRecord | null) => !!asset?.available && !!asset.frameDeclaration && asset.placementReady !== false && (!asset.productionBundle || asset.productionBundle.available)
function permittedRoles(assetKind: ActorKind): SceneActor['role'][] { return assetKind === 'vehicle' ? ['ego', 'traffic'] : assetKind === 'pedestrian' || assetKind === 'cyclist' ? ['traffic'] : ['static'] }
function assetRole(asset: ActorAssetRecord | null): SceneActor['role'] | '' {
  if (!asset) return ''
  const allowed = permittedRoles(asset.kind)
  if (props.role) return allowed.includes(props.role) ? props.role : ''
  return allowed.length === 1 ? allowed[0] : role.value && allowed.includes(role.value) ? role.value : ''
}
function rowRecord(asset: ActorAssetRecord) { return selected.value?.assetId === asset.assetId ? selected.value : asset }
function reason(asset: ActorAssetRecord) {
  if (!asset.available) return asset.availabilityError || '原件不可用'
  if (!asset.frameDeclaration) return asset.frameError || '坐标待审核'
  if (asset.placementReady === false) return asset.frameError || '坐标或摆放条件尚未通过核验'
  if (asset.productionBundle && !asset.productionBundle.available) return asset.productionBundle.availabilityError || '制作包不可用'
  if (!assetRole(asset)) return props.role ? '此分类不支持当前绑定角色' : '请先明确选择车辆角色'
  return `可拖入 · ${roles[assetRole(asset) as SceneActor['role']]}`
}
function shortReason(asset: ActorAssetRecord) {
  if (!asset.available) return '原件不可用'
  if (!asset.frameDeclaration || asset.placementReady === false) return '坐标待核验'
  if (asset.productionBundle && !asset.productionBundle.available) return '制作包缺失'
  if (!assetRole(asset)) return props.role ? '角色不匹配' : '先选车辆角色'
  if (asset.kind === 'road-marking') return '原生未接入'
  return '可拖入'
}
function resetSelection() { controller.abort(); revision++; selected.value = null; version.value = undefined; busy.value = false; localError.value = '' }
watch([kind, query, role], resetSelection)
watch(origin, resetSelection)
watch(() => props.assets, resetSelection)
watch(() => props.disabled, disabled => { if (disabled) resetSelection() })
watch(() => props.loading, loading => { if (loading) resetSelection() })
watch(() => props.role, value => { role.value = value ?? ''; resetSelection() })
watch(kind, value => { if (!props.inline && !props.role && value && value !== 'vehicle') role.value = permittedRoles(value)[0] })
async function choose(id: string, choice: number) {
  if (closed || props.disabled || props.loading || props.inline && busy.value) return
  controller.abort(); controller = new AbortController(); const signal = controller.signal, current = ++revision
  selected.value = null; busy.value = true; localError.value = ''
  try {
    const record = await getAssetVersion(id, choice, signal)
    if (closed || signal.aborted || current !== revision || props.disabled || props.loading) return
    if (record.assetId !== id || record.version !== choice) throw new Error('读回的资产身份或版本与选择不一致')
    selected.value = record; version.value = record.version
    if (props.inline) {
      const chosenRole = assetRole(record)
      if (!ready(record) || !chosenRole) { localError.value = reason(record); return }
      emit('choose', { asset: record, role: chosenRole })
    }
  }
  catch (e) { if (!closed && !signal.aborted && current === revision) localError.value = e instanceof Error ? e.message : '资产版本读取失败' }
  finally { if (!closed && current === revision) busy.value = false }
}
function confirm() { if (closed) return; const chosenRole = assetRole(selected.value); if (props.disabled || props.loading || busy.value || !ready(selected.value) || !selected.value || !chosenRole) { localError.value = '请明确选择原件、坐标与制作包均可用且角色相符的已登记资产版本'; return } emit('choose', { asset: selected.value, role: chosenRole }) }
function drag(event: DragEvent, asset: ActorAssetRecord) {
  const record = rowRecord(asset), chosenRole = assetRole(record)
  if (closed || !props.inline || props.disabled || props.loading || busy.value || !ready(record) || !chosenRole || !event.dataTransfer) { event.preventDefault(); localError.value = reason(record); return }
  try { writeActorDrag(event.dataTransfer, { assetId: record.assetId, version: record.version, role: chosenRole, sourceSha256: record.source.sha256 }) }
  catch (cause) { event.preventDefault(); localError.value = cause instanceof Error ? cause.message : '资产拖拽引用无效' }
}
function escape() { if (!props.inline) emit('close') }
onBeforeUnmount(() => { closed = true; revision++; controller.abort() })
</script>
<template>
  <div :class="inline?'asset-inline':'asset-scrim'" @keydown.esc="escape"><section class="asset-dialog" :role="inline?'region':'dialog'" :aria-modal="inline?undefined:true" :aria-labelledby="inline?undefined:'asset-selection-title'" :aria-label="inline?'已登记参与者资产':undefined">
    <header v-if="!inline"><div><h2 id="asset-selection-title">{{ title || '选择参与者资产' }}</h2><p>明确选择已登记版本与坐标声明，不猜测旧场景缺失的资产绑定。</p></div><button @click="emit('close')" aria-label="关闭资产选择">×</button></header>
    <p v-if="inline" class="drag-note">把可用资产拖入画布。选中多个对象后，拖动任一对象可整体移动。</p>
    <label class="source-choice">资产来源<select v-model="origin" aria-label="参与者资产来源" :disabled="disabled||loading"><option value="registered">已登记制作原件</option><option value="native" :disabled="nativeDisabled">当前 CARLA 原生引用（位姿标记）</option></select></label>
    <NativeAssetChoice v-if="origin==='native'" :disabled="disabled||loading" :role="props.role" @choose="value=>emit('native',value)"/>
    <template v-else>
    <div class="tools">
      <label>{{ inline?'车辆角色':'角色' }}<select aria-label="制作对象角色" v-model="role" :disabled="!!props.role||disabled||loading"><option value="" disabled>请选择角色</option><option v-for="(label,key) in roleChoices" :key="key" :value="key">{{ label }}</option></select></label>
      <label>分类<select aria-label="制作资产分类" v-model="kind" :disabled="disabled||loading"><option value="">全部</option><option v-for="(label,key) in assetKindLabels" :key="key" :value="key">{{ label }}</option></select></label>
      <input v-model="query" aria-label="检索资产" placeholder="中文名或资产编号" :disabled="disabled||loading"/><button @click="emit('refresh')" :disabled="loading||disabled">{{ loading?'读取中…':'刷新' }}</button>
    </div>
    <div class="body">
      <p v-if="!loading&&!filtered.length" class="empty">{{ assets.length?'没有符合条件的已登记资产。':'尚无已登记资产。请先在资产库登记真实原件并审核坐标，再返回刷新。' }}</p>
      <div class="asset-list"><button v-for="asset in filtered" :key="asset.assetId" class="asset-row" :class="{active:selected?.assetId===asset.assetId}" :disabled="disabled||loading||inline&&busy" :draggable="inline&&!disabled&&!loading&&!busy&&ready(rowRecord(asset))&&!!assetRole(rowRecord(asset))" :title="inline?`${asset.name} · ${assetKindLabels[asset.kind]} · 第${rowRecord(asset).version}版 · ${asset.license.name} · SHA-256 ${rowRecord(asset).source.sha256} · ${reason(rowRecord(asset))}`:undefined" :aria-label="inline?`${asset.name}，${assetKindLabels[asset.kind]}，第${rowRecord(asset).version}版，${reason(rowRecord(asset))}`:undefined" @dragstart="drag($event,asset)" @click="choose(asset.assetId,rowRecord(asset).version)"><span v-if="inline" class="drag-handle" aria-hidden="true"/><strong>{{ asset.name }}</strong><span :class="inline?'kind-tag':undefined">{{ assetKindLabels[asset.kind] }}</span><small>{{ inline?`第 ${rowRecord(asset).version} 版 · ${rowRecord(asset).source.sha256.slice(0,12)}…`:`第 ${rowRecord(asset).version} 版 · ${asset.license.name}` }}</small><em :class="{'ready-tag':inline&&shortReason(rowRecord(asset))==='可拖入'}" :title="inline?reason(rowRecord(asset)):undefined">{{ inline?shortReason(rowRecord(asset)):!asset.available?'原件不可用':!asset.frameDeclaration?'坐标待审核':'可读取已登记原件与坐标声明' }}</em></button></div>
      <p v-if="busy" class="note" role="status">正在读取精确资产版本…</p>
      <section v-if="selected" class="selection"><div class="selection-head"><b>{{ selected.name }}</b><label>明确版本<select aria-label="制作资产精确版本" v-model.number="version" :disabled="disabled||loading||busy" @change="version&&choose(selected!.assetId,version)"><option v-for="n in selected.versionNumbers" :key="n" :value="n">第 {{ n }} 版</option></select></label></div><p class="note">{{ selected.available?(selected.placementReady===false||selected.productionBundle&&!selected.productionBundle.available?'坐标或制作包尚未通过可用性核验，禁止添加。':selected.frameDeclaration?'已有坐标声明，添加时再次校验版本和坐标。':'坐标待审核，禁止猜朝向摆放。'):'此版本原件不可用，不能添加。' }}</p><details><summary>资产详情与蓝图标识</summary><dl><dt>资产编号</dt><dd>{{ selected.assetId }}</dd><dt>蓝图标识（待引擎核验）</dt><dd>{{ selected.blueprintId }}</dd><dt>原件摘要</dt><dd>{{ selected.source.sha256 }}</dd><dt>许可证</dt><dd>{{ selected.license.name }} · {{ selected.license.reference }}</dd></dl></details></section>
      <p v-if="error||localError" class="error" role="alert">{{ localError||error }}</p>
    </div>
    <footer v-if="!inline"><span>此处只选择权威资产版本，不创建另一份资产库。</span><button @click="emit('close')">取消</button><button class="primary" @click="confirm" :disabled="disabled||loading||busy||!ready(selected)||!assetRole(selected)">使用所选版本</button></footer>
    </template>
  </section></div>
</template>
<style scoped>
.asset-scrim{position:fixed;inset:0;z-index:75;background:#07111d88;display:flex;align-items:center;justify-content:center}.asset-dialog{width:800px;max-width:calc(100vw - 32px);max-height:calc(100vh - 48px);display:flex;flex-direction:column;border-radius:14px;background:#10212af5;backdrop-filter:blur(18px);box-shadow:0 20px 75px #0005;color:#e1eef5}header{display:flex;justify-content:space-between;align-items:flex-start;padding:20px 24px 12px;gap:12px}h2{font-size:18px;margin:0}header p{font-size:12px;color:#91acbb;margin:8px 0 0}header>button{background:transparent;font-size:21px;padding:0 3px}button,input,select{font:inherit;font-size:12px;border:0;border-radius:6px;padding:8px 11px;background:#254252;color:#dfedf6;min-width:0;box-sizing:border-box}button{cursor:pointer}button:disabled{opacity:.45;cursor:default}.primary{background:#247bbb}.tools{display:flex;gap:10px;align-items:flex-end;flex-wrap:wrap;padding:2px 24px 14px}.tools label{display:flex;flex-direction:column;gap:6px;font-size:11px;color:#9eb9c8}.tools input{flex:1;min-width:120px;height:33px;background:#1b3342;border:1px solid #3b5666}.body{padding:0 24px 16px;overflow:auto;min-height:0}.asset-row{display:grid;grid-template-columns:1fr auto;text-align:left;width:100%;padding:13px 10px;gap:5px 12px;background:transparent;border-bottom:1px dashed #35505e;border-radius:0}.asset-row.active,.asset-row:hover{background:#23465a}.asset-row strong{font-size:13px;font-weight:500}.asset-row span,.asset-row small{font-size:11px;color:#91adbc}.asset-row small{grid-column:1}.asset-row em{font-size:10px;color:#bca080;font-style:normal;text-align:right}.empty{padding:24px 8px;color:#8eabba;font-size:12px;line-height:1.8;text-align:center}.note{font-size:11px;color:#91adbc;line-height:1.8}.selection{border-top:1px dashed #35505e;padding-top:14px;margin-top:15px}.selection-head{display:flex;justify-content:space-between;gap:12px;align-items:center;font-size:12px}.selection-head label{display:flex;gap:8px;align-items:center;font-size:11px}details{font-size:11px;color:#9ab9ca}summary{cursor:pointer}dl{font-size:11px;line-height:1.8}dt{color:#87a7b9;margin-top:10px}dd{margin:4px 0;overflow-wrap:anywhere}.error{font-size:12px;line-height:1.8;color:#ffd0c5;background:#552c2988;padding:10px;border-radius:6px}footer{display:flex;gap:10px;align-items:center;padding:14px 24px 18px;border-top:1px dashed #35505e}footer span{margin-right:auto;color:#8da8b8;font-size:10px;max-width:50%;line-height:1.7}@media(max-width:680px){header,.tools,.body{padding-left:16px;padding-right:16px}.asset-row{grid-template-columns:1fr auto}.asset-row em{grid-column:1/-1;text-align:left}footer{padding:12px 16px;flex-wrap:wrap}footer span{width:100%;max-width:none}}
</style>
<style scoped>.source-choice{display:flex;gap:8px;align-items:center;padding:0 24px;font-size:12px;color:#cbd5e1}.source-choice select{min-width:0;max-width:100%}.asset-dialog>:deep(section[aria-label="当前CARLA原生资产"]){overflow:auto;min-height:0}.asset-inline .source-choice{padding:0;margin:8px 0;flex-direction:column;align-items:stretch}</style>
<style scoped>
.asset-inline .asset-dialog{width:auto;max-width:none;max-height:none;min-width:0;background:none;backdrop-filter:none;border-radius:0;box-shadow:none}.asset-inline .drag-note{font-size:10px;line-height:1.55;color:#94a3b8;margin:0 0 8px;max-width:34ch}.asset-inline .tools{display:grid;grid-template-columns:1fr 1fr;gap:6px;padding:0 0 8px}.asset-inline .tools label{min-width:0;gap:4px}.asset-inline .tools select{width:100%;padding:7px;font-size:11px}.asset-inline .tools input{width:100%;min-width:0;font-size:11px;padding:7px}.asset-inline .tools>button{font-size:10px;padding:7px}.asset-inline .body{padding:0;max-height:300px}.asset-inline .asset-row{position:relative;padding:8px 5px 8px 19px;gap:3px 7px;grid-template-columns:minmax(0,1fr) auto;border-bottom:1px solid #263447}.asset-inline .asset-row strong{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11px}.asset-inline .asset-row .kind-tag{justify-self:end;max-width:90px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;border:1px solid #334155;border-radius:999px;padding:1px 6px;color:#a9c1d2;font-size:9px}.asset-inline .asset-row small{grid-column:1;font:9px/1.4 ui-monospace,Consolas,monospace;color:#788da3;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.asset-inline .asset-row em{grid-column:2;grid-row:2;justify-self:end;max-width:95px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:9px}.asset-inline .asset-row em.ready-tag{color:#70c89a}.asset-inline .drag-handle{position:absolute;left:5px;top:50%;width:8px;height:14px;transform:translateY(-50%);opacity:.38;background:radial-gradient(circle,#94a3b8 1px,transparent 1.5px) 0 0/5px 5px,radial-gradient(circle,#94a3b8 1px,transparent 1.5px) 3px 0/5px 5px}.asset-inline .asset-row[draggable=true]{cursor:grab}.asset-inline .asset-row[draggable=true]:active{cursor:grabbing}.asset-inline .asset-row[draggable=true]:hover .drag-handle{opacity:.9}.asset-inline .asset-row:focus-visible{outline:2px solid #3b82f6;outline-offset:-2px}.asset-inline .asset-row:hover{background:#162334}.asset-inline .empty{font-size:11px;padding:12px 0}.asset-inline .selection{margin-top:9px;padding-top:9px}.asset-inline .selection-head{align-items:flex-start;flex-wrap:wrap}.asset-inline .selection-head label{width:100%;justify-content:space-between}.asset-inline .selection-head select{font-size:11px;padding:6px}.asset-inline .note,.asset-inline details{font-size:10px}
</style>
