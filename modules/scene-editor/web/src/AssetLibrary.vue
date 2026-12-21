<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import AssetPreview from './AssetPreview.vue'
import { AssetFailure, assetDocument, assetKindLabels, effectLabels, getAssetVersion, physicsLabels,
  readAssetFile, readonlyKeys, retireAsset, saveAssetDocument, useActorAssets, validateAssetDocument,
  type ActorAssetDocument, type ActorAssetRecord, type ActorKind, type AssetPhysics } from './assetTypes'

type DraftDimensions = { lengthM: number | null; widthM: number | null; heightM: number | null }
type AssetDraft = Omit<ActorAssetDocument, 'dimensions' | 'collision'> & {
  dimensions: DraftDimensions
  collision: { shape: string; dimensions: DraftDimensions; center: { x: number | null; y: number | null; z: number | null }; meshSha256?: string | null }
}

const { assets, loading, error, status, load } = useActorAssets()
const selected = shallowRef<ActorAssetRecord | null>(null), kind = ref<ActorKind | ''>(''), search = ref(''), detailBusy = ref(false)
const actionError = ref(''), actionStatus = ref(''), writing = ref(false), dialog = ref(false), confirmRetire = ref(false)
const draft = ref<AssetDraft | null>(null), expectedVersion = ref<number | undefined>(), rawFile = shallowRef<File | null>(null), fileBusy = ref(false)
const jsonInput = ref<HTMLInputElement>(), fileInput = ref<HTMLInputElement>(), jsonError = ref(''), newKey = ref('massKg')
const selectionId = ref(''), choiceVersion = ref<number>(), controller = new AbortController()
let detailController: AbortController | undefined, selectionRevision = 0, editRevision = 0
const filtered = computed(() => assets.value.filter(a => (!kind.value || a.kind === kind.value) && `${a.name} ${a.assetId}`.toLowerCase().includes(search.value.toLowerCase())))
const latest = computed(() => assets.value.find(a => a.assetId === selected.value?.assetId))
const editable = computed(() => !!selected.value && latest.value?.status === 'active' && !writing.value && !detailBusy.value)
const shapeLabels: Record<string, string> = { box: '长方体', capsule: '胶囊体', 'convex-hull': '凸包网格', mesh: '网格' }
const draftParameters = computed(() => Object.keys(physicsLabels).filter(key => !draft.value?.physics.some(p => p.key === key)))
function failure(e: unknown) { return e instanceof AssetFailure ? e.message : '请求处理失败，请核对主平台状态后再操作' }
function resetSelection() { detailController?.abort(); selectionRevision++; selected.value = null; selectionId.value = ''; choiceVersion.value = undefined; detailBusy.value = false }
async function refresh() { resetSelection(); await load(kind.value) }
watch(kind, () => { void refresh() })
watch(filtered, rows => { if (selectionId.value && !rows.some(a => a.assetId === selectionId.value)) resetSelection() })
async function choose(id: string, version?: number) {
  detailController?.abort(); detailController = new AbortController(); const signal = AbortSignal.any([controller.signal, detailController.signal]), revision = ++selectionRevision
  selected.value = null; selectionId.value = id; detailBusy.value = true; actionError.value = ''
  try {
    const record = await getAssetVersion(id, version, signal)
    if (signal.aborted || revision !== selectionRevision) return
    selected.value = record; choiceVersion.value = record.version
  } catch (e) { if (!signal.aborted && revision === selectionRevision) actionError.value = failure(e) }
  finally { if (revision === selectionRevision) detailBusy.value = false }
}
function blank(): AssetDraft {
  const dimensions = () => ({ lengthM: null, widthM: null, heightM: null })
  return { schemaVersion: 'aw-hil.actor-asset/1', assetId: '', version: 1, kind: 'vehicle', name: '', blueprintId: '', dimensions: dimensions(),
    collision: { shape: '', dimensions: dimensions(), center: { x: null, y: null, z: null }, meshSha256: null },
    physics: readonlyKeys.map(key => ({ key, value: null, unit: '', source: '', effect: 'unavailable', reason: 'CARLA 运行时忽略写入，回读仍是蓝图原值' })),
    license: { name: '', reference: '' }, source: { fileName: '', sha256: '', origin: '', tool: null, toolVersion: null } }
}
function create() { editRevision++; draft.value = blank(); expectedVersion.value = undefined; rawFile.value = null; jsonError.value = ''; dialog.value = true }
async function newVersion() {
  const target = selected.value, selection = selectionRevision
  if (!target) return
  writing.value = true; actionError.value = ''
  try {
    const current = await getAssetVersion(target.assetId, undefined, controller.signal)
    if (controller.signal.aborted || selectionRevision !== selection || selected.value !== target) return
    if (current.status !== 'active') throw new AssetFailure('资产已退役，不能再登记新版本')
    editRevision++; draft.value = structuredClone(assetDocument(target)); draft.value.version = current.version + 1
    expectedVersion.value = current.version; rawFile.value = null; jsonError.value = ''; dialog.value = true
  } catch (e) { if (!controller.signal.aborted && selectionRevision === selection && selected.value === target) actionError.value = failure(e) } finally { writing.value = false }
}
function changeKind() {
  if (draft.value?.kind === 'vehicle') for (const key of readonlyKeys) if (!draft.value.physics.some(p => p.key === key)) draft.value.physics.push({ key, value: null, unit: '', source: '', effect: 'unavailable', reason: 'CARLA 运行时忽略写入，回读仍是蓝图原值' })
}
function addPhysics() {
  if (!draft.value || !draftParameters.value.includes(newKey.value)) return
  draft.value.physics.push({ key: newKey.value, value: null, unit: '', source: '', effect: 'unavailable', reason: '' })
}
function changeEffect(p: AssetPhysics) { if (p.effect === 'unavailable') p.value = null }
async function selectFile(event: Event) {
  const input = event.target as HTMLInputElement, file = input.files?.[0]; input.value = ''
  if (!file || !draft.value) return
  const revision = ++editRevision; rawFile.value = null; fileBusy.value = true; jsonError.value = ''
  try {
    const inspected = await readAssetFile(file)
    if (!dialog.value || revision !== editRevision) return
    rawFile.value = file; draft.value.source.fileName = file.name; draft.value.source.sha256 = inspected.sha256
  } catch (e) { if (revision === editRevision) jsonError.value = failure(e) }
  finally { if (revision === editRevision) fileBusy.value = false }
}
async function importJson(event: Event) {
  const input = event.target as HTMLInputElement, file = input.files?.[0]; input.value = ''
  if (!file || !draft.value) return
  const revision = ++editRevision; jsonError.value = ''; fileBusy.value = true
  try {
    if (file.size > 1024 * 1024) throw new AssetFailure('资产登记文档不能超过 1 MiB')
    let value: unknown
    try { value = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())) }
    catch { throw new AssetFailure('登记文档不是有效的 UTF-8 JSON') }
    const document = validateAssetDocument(value)
    if (!dialog.value || revision !== editRevision) return
    if (expectedVersion.value !== undefined && document.assetId !== draft.value.assetId) throw new AssetFailure('新版本不能更换资产编号')
    if (document.version !== (expectedVersion.value ?? 0) + 1) throw new AssetFailure('登记文档版本与本次新建或更新操作不一致')
    draft.value = document; rawFile.value = null
  } catch (e) { if (revision === editRevision) jsonError.value = failure(e) }
  finally { if (revision === editRevision) fileBusy.value = false }
}
function closeDialog() { if (writing.value) return; editRevision++; dialog.value = false; rawFile.value = null; fileBusy.value = false }
async function save() {
  if (writing.value || fileBusy.value || !draft.value) return
  jsonError.value = ''; writing.value = true
  try {
    const document = validateAssetDocument(draft.value)
    const back = await saveAssetDocument(document, rawFile.value, expectedVersion.value, controller.signal)
    dialog.value = false; editRevision++; rawFile.value = null
    actionStatus.value = `资产「${back.name}」第 ${back.version} 版已保存并独立读回，未声称引擎导入成功`
    await load(kind.value); await choose(back.assetId, back.version)
  } catch (e) { jsonError.value = failure(e) } finally { writing.value = false }
}
async function retire() {
  const target = selected.value
  if (!target || writing.value) return
  writing.value = true; actionError.value = ''
  try {
    const back = await retireAsset(target, controller.signal)
    confirmRetire.value = false; actionStatus.value = '资产已退役并读回确认，历史版本和原件保留'
    await load(kind.value); await choose(back.assetId, back.version)
  } catch (e) { actionError.value = failure(e) } finally { writing.value = false }
}
function safeLicenseLink(value: string) { try { const url = new URL(value); return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : null } catch { return null } }
onMounted(() => void load())
onBeforeUnmount(() => { controller.abort(); detailController?.abort(); editRevision++ })
</script>

<template>
  <main class="library">
    <header class="top floating"><a href="/">〈 场景编辑</a><span class="divider"/><h1>参与者资产库</h1><span class="sub">唯一主平台登记库</span><nav><button @click="refresh" :disabled="loading || writing">重新读取</button><button class="primary" @click="create" :disabled="writing">登记资产</button></nav></header>
    <section class="filters floating"><label>分类<select v-model="kind"><option value="">全部分类</option><option v-for="(label,id) in assetKindLabels" :key="id" :value="id">{{ label }}</option></select></label><label>检索<input v-model="search" placeholder="中文名或资产编号"/></label><span>{{ status }}</span></section>
    <section class="content">
      <aside class="asset-list floating" aria-label="资产列表"><p v-if="error" class="error" role="alert">{{ error }}</p><p v-else-if="!loading && !filtered.length" class="empty">{{ assets.length ? '没有符合条件的资产' : '资产库为空。请登记有许可、来源和实际原件的资产。' }}</p><button v-for="asset in filtered" :key="asset.assetId" class="asset-row" :class="{active:selectionId===asset.assetId}" @click="choose(asset.assetId)" :disabled="writing"><span>{{ assetKindLabels[asset.kind] }}</span><strong>{{ asset.name }}</strong><small>第 {{ asset.version }} 版 · {{ asset.license.name }}</small><em>{{ asset.status === 'retired' ? '已退役' : asset.available ? '原件已核验' : '原件不可用' }}</em></button></aside>
      <section class="details floating"><p v-if="detailBusy" class="empty" role="status">正在读取所选版本，旧预览已清空…</p><div v-else-if="selected" class="detail-body">
        <header class="detail-head"><div><h2>{{ selected.name }}</h2><p>{{ assetKindLabels[selected.kind] }} · {{ selected.status === 'retired' ? '已退役' : '登记资料，待引擎验证' }}</p></div><label>版本<select v-model.number="choiceVersion" @change="choose(selected.assetId, choiceVersion)" :disabled="writing"><option v-for="n in selected.versionNumbers" :key="n" :value="n">第 {{ n }} 版</option></select></label><button @click="newVersion" :disabled="!editable">登记新版本</button><button class="danger" @click="confirmRetire = true" :disabled="!editable || selected.version !== latest?.version">退役资产</button></header>
        <div class="detail-main"><AssetPreview :asset="selected"/><section class="metadata"><dl><dt>资产编号</dt><dd>{{ selected.assetId }}</dd><dt>蓝图标识（待引擎核验）</dt><dd>{{ selected.blueprintId }}</dd><dt>几何尺寸</dt><dd>{{ selected.dimensions.lengthM }} × {{ selected.dimensions.widthM }} × {{ selected.dimensions.heightM }} 米</dd><dt>碰撞体制作声明</dt><dd>{{ shapeLabels[selected.collision.shape] }} · {{ selected.collision.dimensions.lengthM }} × {{ selected.collision.dimensions.widthM }} × {{ selected.collision.dimensions.heightM }} 米</dd><dt>许可证</dt><dd><a v-if="safeLicenseLink(selected.license.reference)" :href="safeLicenseLink(selected.license.reference)!" target="_blank" rel="noreferrer">{{ selected.license.name }}</a><span v-else>{{ selected.license.name }}</span><small>{{ selected.license.reference }}</small></dd><dt>源文件与来源</dt><dd>{{ selected.source.fileName }}<small>{{ selected.source.origin }}</small></dd><dt>文件摘要</dt><dd class="hash">{{ selected.source.sha256 }}</dd></dl><p class="warning">原件可读仅表示制作文件完整，不代表蓝图存在、碰撞体或物理参数已在 CARLA 生效。</p><p class="warning" v-if="!selected.available">当前原件未通过核验或已退役，不能作为可用资产添加到场景。</p></section></div>
        <section class="physics"><h3>物理参数与生效边界</h3><div v-for="p in selected.physics" :key="p.key" class="parameter"><b>{{ physicsLabels[p.key] }}</b><span>{{ p.value === null || p.value === undefined ? '未接入' : `${p.value} ${p.unit}` }}</span><span>{{ effectLabels[p.effect] }}</span><small>来源：{{ p.source }}<template v-if="p.reason">；{{ p.reason }}</template></small></div><p v-if="!selected.physics.length" class="note">此资产未登记物理参数。</p></section>
      </div><p v-else class="empty">选择资产，核对版本、来源和真实原件预览。</p></section>
    </section>
    <footer class="foot" role="status">{{ actionStatus || '资产登记与模型预览不代表已导入 CARLA。四项轮胎与悬架参数保持只读或未接入。' }}</footer>
    <p v-if="actionError" class="toast error" role="alert">{{ actionError }}<button @click="actionError = ''" aria-label="关闭提示">×</button></p>
    <div v-if="dialog" class="scrim" @keydown.esc="closeDialog"><section class="dialog floating" role="dialog" aria-modal="true" aria-labelledby="asset-dialog-title"><header><div><h2 id="asset-dialog-title">{{ expectedVersion === undefined ? '登记资产' : '登记新版本' }}</h2><p>填写已核验资料。先保存原件，再登记文档并独立读回。</p></div><button @click="closeDialog" :disabled="writing" aria-label="关闭登记弹窗">×</button></header>
      <div class="form" v-if="draft"><div class="section-title"><b>资产与实际原件</b><button @click="jsonInput?.click()" :disabled="writing || fileBusy">导入登记文档</button><input ref="jsonInput" type="file" accept=".json,application/json" hidden @change="importJson"/></div><div class="two"><label>中文名称<input v-model="draft.name" :disabled="writing" maxlength="128"/></label><label>分类<select v-model="draft.kind" @change="changeKind" :disabled="writing"><option v-for="(label,id) in assetKindLabels" :key="id" :value="id">{{ label }}</option></select></label><label>资产编号<input v-model="draft.assetId" :readonly="expectedVersion !== undefined" :disabled="writing"/></label><label>版本<input :value="draft.version" readonly/></label><label class="full">蓝图标识<input v-model="draft.blueprintId" :disabled="writing" placeholder="来自实际 CARLA 蓝图库，不能凭空填写"/></label></div>
        <div class="file-row"><button @click="fileInput?.click()" :disabled="writing || fileBusy">{{ fileBusy ? '原件校验中…' : '选择 GLB 原件' }}</button><span>{{ rawFile?.name || (expectedVersion !== undefined ? '不更换文件时复用已核验的上一版原件' : '必须选择实际原件') }}</span><input ref="fileInput" type="file" accept=".glb,model/gltf-binary" hidden @change="selectFile"/></div><p class="hash note">{{ draft.source.sha256 || '选中文件后计算摘要，不手填伪造值' }}</p>
        <div class="section-title"><b>来源与许可</b></div><div class="two"><label class="full">源文件来源<input v-model="draft.source.origin" :disabled="writing" placeholder="可核验的项目地址或来源记录"/></label><label>许可证名称<input v-model="draft.license.name" :disabled="writing"/></label><label>许可证原文或出处<input v-model="draft.license.reference" :disabled="writing"/></label><label>制作工具（可选）<input v-model="draft.source.tool" :disabled="writing" @change="draft.source.tool ||= null"/></label><label>工具版本（可选）<input v-model="draft.source.toolVersion" :disabled="writing" @change="draft.source.toolVersion ||= null"/></label></div>
        <div class="section-title"><b>已核验几何尺寸（米）</b></div><div class="triple"><label>长<input v-model.number="draft.dimensions.lengthM" type="number" step="any" :disabled="writing"/></label><label>宽<input v-model.number="draft.dimensions.widthM" type="number" step="any" :disabled="writing"/></label><label>高<input v-model.number="draft.dimensions.heightM" type="number" step="any" :disabled="writing"/></label></div><div class="section-title"><b>碰撞体制作声明</b><select v-model="draft.collision.shape" @change="!['convex-hull','mesh'].includes(draft.collision.shape) && (draft.collision.meshSha256 = null)" :disabled="writing"><option disabled value="">选择已核验形状</option><option v-for="(label,key) in shapeLabels" :key="key" :value="key">{{ label }}</option></select></div><div class="triple"><label>长<input v-model.number="draft.collision.dimensions.lengthM" type="number" step="any" :disabled="writing"/></label><label>宽<input v-model.number="draft.collision.dimensions.widthM" type="number" step="any" :disabled="writing"/></label><label>高<input v-model.number="draft.collision.dimensions.heightM" type="number" step="any" :disabled="writing"/></label><label>中心东坐标<input v-model.number="draft.collision.center.x" type="number" step="any" :disabled="writing"/></label><label>中心北坐标<input v-model.number="draft.collision.center.y" type="number" step="any" :disabled="writing"/></label><label>中心高程<input v-model.number="draft.collision.center.z" type="number" step="any" :disabled="writing"/></label></div><label v-if="['convex-hull','mesh'].includes(draft.collision.shape)" class="stack">碰撞网格摘要<input v-model="draft.collision.meshSha256" :disabled="writing"/></label>
        <div class="section-title"><b>物理参数</b><div><select v-model="newKey" :disabled="writing"><option v-for="key in draftParameters" :key="key" :value="key">{{ physicsLabels[key] }}</option></select><button @click="addPhysics" :disabled="writing || !draftParameters.length">添加参数</button></div></div><p class="note">四项轮胎与悬架参数仅能登记只读或未接入信息。字段登记不会向引擎写值。</p><fieldset v-for="(p,i) in draft.physics" :key="p.key"><legend>{{ physicsLabels[p.key] }}</legend><div class="two"><label>生效方式<select v-model="p.effect" @change="changeEffect(p)" :disabled="writing"><option v-for="(label,id) in effectLabels" :key="id" :value="id" :disabled="readonlyKeys.includes(p.key) && !['read-only','unavailable'].includes(id) || p.key==='wheelbaseM' && id==='runtime'">{{ label }}</option></select></label><label>数值<input v-model.number="p.value" type="number" step="any" :disabled="writing || p.effect==='unavailable'" :placeholder="p.effect==='unavailable' ? '未接入不填数值' : '填写有来源的数值'"/></label><label>单位<input v-model="p.unit" :disabled="writing"/></label><label>来源<input v-model="p.source" :disabled="writing"/></label><label class="full">原因说明<input v-model="p.reason" :disabled="writing"/></label></div><button v-if="!readonlyKeys.includes(p.key) || draft.kind !== 'vehicle'" @click="draft.physics.splice(i,1)" :disabled="writing">移除此参数</button></fieldset><p v-if="jsonError" class="error" role="alert">{{ jsonError }}</p></div>
      <footer><span>历史版本不会覆盖。失败或结果未知时禁止自动重发。</span><button @click="closeDialog" :disabled="writing">取消</button><button class="primary" @click="save" :disabled="writing || fileBusy">{{ writing ? '保存与读回中…' : '保存并读回核验' }}</button></footer></section></div>
    <div v-if="confirmRetire && selected" class="scrim"><section class="confirm floating" role="dialog" aria-modal="true" aria-labelledby="retire-title"><h2 id="retire-title">退役「{{ selected.name }}」</h2><p>平台会重新检查当前场景和全部历史版本引用。存在引用时拒绝退役；成功后保留历史资料与原件。</p><p v-if="actionError" class="error">{{ actionError }}</p><footer><button @click="confirmRetire = false" :disabled="writing">取消</button><button class="danger" @click="retire" :disabled="writing">{{ writing ? '核对中…' : '确认退役' }}</button></footer></section></div>
  </main>
</template>

<style scoped>
.library{position:fixed;inset:0;overflow:hidden;background:#0b1520;color:#edf5f7;font-family:"Microsoft YaHei",system-ui,sans-serif}.floating{background:#111f2bef;backdrop-filter:blur(18px);border-radius:12px;box-shadow:0 14px 45px #0004}button{font:inherit;font-size:12px;color:#d7e8ee;background:#28404f;border:0;border-radius:6px;padding:8px 12px;cursor:pointer}button:hover{background:#35566a}button:disabled{opacity:.45;cursor:not-allowed}.primary{background:#2677b7;color:white}.danger{color:#ffc5b7;background:#552e2c}input,select{font:inherit;font-size:12px;min-width:0;border:1px solid #3d5666;border-radius:6px;background:#1e3342;color:#e9f2f5;padding:7px 9px;box-sizing:border-box}input[readonly]{color:#92a9b6;background:#182a36}.top{position:absolute;top:18px;left:20px;right:20px;min-height:56px;display:flex;align-items:center;gap:14px;padding:0 18px;box-sizing:border-box}.top a{color:#a9c0ce;text-decoration:none;font-size:13px}.divider{border-left:1px solid #46606f;height:20px}h1{font-size:18px;margin:0}.sub{font-size:12px;color:#8da8b6}nav{margin-left:auto;display:flex;gap:8px}.filters{position:absolute;left:20px;right:20px;top:88px;display:flex;align-items:center;gap:20px;padding:12px 16px;font-size:12px;color:#b9cbd5;box-sizing:border-box}.filters label{display:flex;align-items:center;gap:8px}.filters select{min-width:110px}.filters input{width:230px}.filters>span{margin-left:auto;color:#86a5b5}.content{position:absolute;top:158px;bottom:62px;left:20px;right:20px;display:grid;grid-template-columns:280px minmax(0,1fr);gap:14px}.asset-list{overflow:auto;padding:9px}.asset-row{width:100%;display:grid;grid-template-columns:50px minmax(0,1fr);text-align:left;gap:4px 9px;padding:12px;border-bottom:1px dashed #2c414e;background:transparent;border-radius:6px}.asset-row:hover,.asset-row.active{background:#20394a}.asset-row>span{grid-row:1/4;color:#77b9df;font-size:11px}.asset-row strong{font-size:13px;overflow-wrap:anywhere}.asset-row small{font-size:11px;color:#9bb0ba}.asset-row em{font-style:normal;font-size:10px;color:#7fc89f}.empty{padding:45px 20px;color:#8da5b2;text-align:center;font-size:13px}.error{color:#ffc6bb;font-size:12px;line-height:1.8;overflow-wrap:anywhere}.details{overflow:auto}.detail-body{padding:18px}.detail-head{display:flex;align-items:center;gap:12px;margin-bottom:16px;flex-wrap:wrap}.detail-head>div{margin-right:auto}.detail-head h2{margin:0;font-size:18px}.detail-head p{margin:6px 0 0;color:#91a8b5;font-size:12px}.detail-head label{font-size:12px;display:flex;align-items:center;gap:8px}.detail-main{display:grid;grid-template-columns:minmax(280px,1fr) 290px;gap:18px}.metadata dl{margin:0;font-size:12px;line-height:1.65}.metadata dt{color:#839eac;margin-top:10px}.metadata dt:first-child{margin-top:0}.metadata dd{margin:0;color:#e1ebee;overflow-wrap:anywhere}.metadata dd small{display:block;color:#8fa7b5;font-size:11px}.metadata a{color:#89c4e4}.hash{font-family:ui-monospace;font-size:10px;overflow-wrap:anywhere}.warning{font-size:11px;color:#e4b789;line-height:1.7}.physics{border-top:1px dashed #35515e;margin-top:20px;padding-top:16px}.physics h3{font-size:13px;margin:0 0 12px}.parameter{display:grid;grid-template-columns:150px 1fr 100px;gap:8px;border-bottom:1px dashed #29404d;padding:9px 0;font-size:12px}.parameter b{font-weight:500}.parameter small{grid-column:1/-1;color:#8fa7b5;line-height:1.7}.foot{position:absolute;bottom:18px;left:20px;right:20px;color:#91aab8;font-size:11px}.toast{position:absolute;top:145px;left:35%;right:24px;background:#502925f5;border-radius:8px;padding:10px 15px;z-index:30}.toast button{float:right;background:transparent}.scrim{position:absolute;inset:0;background:#07111d99;display:flex;align-items:center;justify-content:center;z-index:40}.dialog{width:780px;max-width:calc(100vw - 32px);max-height:calc(100vh - 48px);display:flex;flex-direction:column}.dialog>header{padding:20px 24px 14px;display:flex;justify-content:space-between;gap:16px}.dialog h2,.confirm h2{font-size:18px;margin:0}.dialog header p{color:#8fa7b5;font-size:12px;margin:8px 0 0}.dialog>header>button{font-size:20px;background:transparent;padding:0 4px;align-self:flex-start}.form{overflow:auto;padding:0 24px 18px}.section-title{display:flex;align-items:center;justify-content:space-between;margin:16px 0 12px;padding-top:16px;border-top:1px dashed #385360;font-size:13px;gap:12px}.section-title:first-child{border-top:0;margin-top:0}.section-title>div{display:flex;gap:7px}.section-title button{background:transparent;color:#87bada;padding:4px 0}.two{display:grid;grid-template-columns:1fr 1fr;gap:12px 24px}.two label,.triple label{display:flex;flex-direction:column;gap:6px;color:#a8becb;font-size:11px}.two input,.two select{width:100%}.full{grid-column:1/-1}.triple{display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px}.triple input{width:100%}.file-row{display:flex;align-items:center;gap:12px;margin-top:14px}.file-row span{font-size:11px;color:#8fa7b5;overflow-wrap:anywhere}.note{font-size:11px;color:#8fa7b5;line-height:1.8}.stack{display:flex;flex-direction:column;gap:6px;font-size:11px;color:#a8becb;margin-top:12px}fieldset{border:1px dashed #385360;border-radius:7px;margin:12px 0;padding:12px}legend{font-size:12px;color:#b6cbd6;padding:0 7px}fieldset>button{font-size:10px;background:transparent;color:#bf9c8e;padding:9px 0 0}.dialog>footer{display:flex;align-items:center;gap:10px;padding:14px 24px 20px;border-top:1px dashed #385360}.dialog footer span{margin-right:auto;font-size:10px;color:#8fa7b5;max-width:50%;line-height:1.7}.confirm{width:400px;max-width:calc(100vw - 48px);padding:24px}.confirm p{font-size:12px;line-height:1.9;color:#a5bbc8}.confirm footer{display:flex;justify-content:flex-end;gap:10px;margin-top:20px}
@media(max-width:1100px){.detail-main{grid-template-columns:1fr}.metadata dl{display:grid;grid-template-columns:95px minmax(0,1fr);gap:8px}.metadata dt{margin:0}.content{grid-template-columns:240px minmax(0,1fr)}}@media(max-width:720px){.library{overflow:auto}.top{position:relative;left:auto;right:auto;top:auto;margin:12px;padding:12px;flex-wrap:wrap}.top .sub{display:none}.top nav{margin-left:auto}.filters{position:relative;left:auto;right:auto;top:auto;margin:0 12px 12px;flex-wrap:wrap;gap:10px}.filters input{width:180px}.filters>span{width:100%;margin:0}.content{position:relative;inset:auto;display:flex;flex-direction:column;margin:0 12px;gap:12px}.asset-list{max-height:230px}.details{min-height:160px;overflow:visible}.detail-main{display:flex;flex-direction:column}.detail-main :deep(.preview-frame){height:340px;min-height:340px}.detail-head{gap:8px}.detail-head>div{width:100%}.detail-head button{padding:7px 9px}.foot{position:relative;inset:auto;margin:16px 12px;line-height:1.8}.parameter{grid-template-columns:1fr 1fr}.parameter>span:last-of-type{grid-column:1/-1}.toast{position:fixed;top:auto;bottom:12px;left:12px;right:12px}.scrim{position:fixed}.dialog{max-height:calc(100vh - 32px)}.dialog>header,.form{padding-left:16px;padding-right:16px}.two{grid-template-columns:1fr;gap:12px}.two .full{grid-column:auto}.triple{gap:8px}.section-title{align-items:flex-start;flex-wrap:wrap}.dialog>footer{padding:12px 16px;flex-wrap:wrap}.dialog footer span{max-width:none;width:100%}}
</style>
