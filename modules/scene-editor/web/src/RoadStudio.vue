<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { discardRoadForComposer, storeRoadForComposer } from './toolRoadTransfer'
import RoadViewport from './RoadViewport.vue'
import { resizeFromHandle, useRoadDraft } from './roads'

const { templates, request, external, artifact, stale, usable, busy, storing, connecting, message, error, writeError,
  choose, loadTemplates, generate, store, exportRoad } = useRoadDraft()
const router = useRouter(), transferring = ref(false)
const settings = ref(true), details = ref(false), selectedRoad = ref(''), importInput = ref<HTMLInputElement>()
const activeTemplate = computed(() => templates.value.find(t => t.id === request.value?.parameters.template))
const selected = computed(() => artifact.value?.preview.roads.find(r => r.id === selectedRoad.value))
const alert = computed(() => [writeError.value, error.value].filter(Boolean).join('。'))

watch(() => artifact.value?.preview, preview => { selectedRoad.value = preview?.roads[0]?.id || '' })
function changeTemplate(event: Event) { choose((event.target as HTMLSelectElement).value) }
function resize(handle: 'length' | 'radius' | 'approach', value: number) {
  if (request.value && !external.value && usable.value) request.value = resizeFromHandle(request.value, handle, value)
}
function addSegment() {
  if (!request.value) return
  const road = usable.value ? selected.value : undefined
  if (!road && !external.value) { error.value = '请先生成并选择道路，再添加摩擦分段'; return }
  if (road && !road.lanes.some(l => l.type === 'driving')) { error.value = '请先选择包含机动车道的路段'; return }
  const segments = request.value.segments
  const startM = road ? segments.filter(s => s.roadId === road.id).slice(-1)[0]?.endM ?? 0 : 0
  if (road && startM >= road.lengthM) { error.value = '该道路最后一段已到终点，请先调整分段范围'; return }
  segments.push({ roadId: road?.id || '', startM, endM: road?.lengthM ?? 0, roadMu: request.value.roadMu })
}
async function download() {
  const result = await exportRoad()
  if (!result) return
  const url = URL.createObjectURL(result.blob), link = document.createElement('a')
  try { link.href = url; link.download = result.name; link.click() }
  finally { URL.revokeObjectURL(url) }
}
function importRoad(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !request.value) return
  external.value = file
  void generate()
}
async function reconnect() {
  if (connecting.value || busy.value) return
  await loadTemplates()
  if (request.value && !error.value) await generate()
}
async function compose() {
  const target = artifact.value
  if (!target || !usable.value || transferring.value) return
  transferring.value = true; error.value = ''
  try {
    if (!target.storageVerified) throw new Error('请先保存主平台原件，逐字节读回确认后再用于场景编排')
    await storeRoadForComposer(target)
    if (artifact.value !== target || !usable.value) {
      discardRoadForComposer()
      throw new Error('道路参数已变化，请使用当前已校验的产物')
    }
    await router.push('/compose')
  } catch (cause) { error.value = cause instanceof Error ? cause.message : '道路交接失败' }
  finally { transferring.value = false }
}
onMounted(loadTemplates)
</script>

<template>
  <main class="studio">
    <RoadViewport :preview="artifact?.preview || null" :request="external ? null : request" :stale="stale"
      @resize="resize" @road="selectedRoad = $event" />
    <header class="floating toolbar">
      <a href="/" class="return">〈 场景编辑</a><span class="divider" />
      <h1>道路制作</h1><span class="subtitle">OpenDRIVE 1.6</span>
      <nav><button v-if="!request || error" @click="reconnect" :disabled="connecting || busy">{{ connecting ? '正在连接…' : '重新连接道路服务' }}</button><button @click="settings = true">道路参数</button><button @click="importInput?.click()" :disabled="busy || !request">导入原件</button>
        <button :disabled="!usable || storing" @click="download">导出道路</button>
        <button :disabled="!usable || storing" @click="store">保存主平台原件</button>
        <button :disabled="!usable || storing || transferring" class="primary" @click="compose">{{ transferring ? '道路交接中…' : '用于场景编排' }}</button></nav>
      <input ref="importInput" type="file" accept=".xodr" hidden @change="importRoad" />
    </header>
    <div class="floating state" role="status"><span class="dot" :class="{ pending: busy || stale }" />
      <span>{{ busy ? (external ? '原件校验中' : '生成与校验中') : !artifact ? '尚无道路产物' : stale ? '当前为上版预览，禁止保存' : external ? '外部道路校验通过' : '几何校验通过' }}</span>
      <span v-if="artifact?.sourceToolVersion">{{ artifact.sourceTool }} {{ artifact.sourceToolVersion }}</span>
    </div>
    <aside v-if="artifact" class="floating road-list">
      <div class="list-title">路段 <small>{{ artifact.preview.roads.length }}</small><button @click="details = !details">{{ details ? '收起详情' : '查看详情' }}</button></div>
      <select v-model="selectedRoad" aria-label="选择道路"><option v-for="road in artifact.preview.roads" :key="road.id" :value="road.id">道路 {{ road.id }} · {{ road.lengthM.toFixed(1) }} 米</option></select>
      <dl v-if="details && selected"><dt>机动车道</dt><dd>{{ selected.lanes.filter(l => l.type === 'driving').length }} 条</dd>
        <dt>连接路口</dt><dd>{{ selected.junctionId === '-1' ? '普通路段' : selected.junctionId }}</dd>
        <dt>文件摘要</dt><dd class="hash">{{ artifact.sha256 }}</dd>
        <dt>主平台存储</dt><dd>{{ stale ? '上版预览' : artifact.storageVerified ? '已读回核验' : '尚未核验' }}</dd>
        <dt>引擎加载</dt><dd>未验</dd></dl>
      <p v-if="external">外部道路按原件预览，几何只读。可在道路参数中核对摩擦分段。</p>
      <p v-else>蓝色中心线与圆点为制作辅助。拖动圆点调整模板尺寸，旋转拖动空白，滚轮缩放。</p>
    </aside>
    <footer class="floating status"><span>{{ message }}</span><button v-if="stale && request" :disabled="busy" @click="generate">{{ external ? '重新校验' : '重新生成' }}</button></footer>
    <div v-if="alert" class="failure" role="alert">{{ alert }}<button @click="error = ''; writeError = ''" aria-label="关闭错误提示">×</button></div>
    <div v-if="settings" class="scrim" @click.self="settings = false">
      <section class="config floating" role="dialog" aria-modal="true" aria-labelledby="road-config-title" @keydown.esc="settings = false">
        <header><div><h2 id="road-config-title">道路参数</h2><p v-if="external">外部原件仅校验摩擦声明，选择新模板将替换当前预览。</p><p v-else>参数变化后重新生成真实几何并校验，原件保存到主平台。</p></div><button @click="settings = false" aria-label="关闭道路参数">×</button></header>
        <div v-if="request" class="fields">
          <p v-if="external" class="note wide">当前原件 · {{ external.name }}</p>
          <label class="wide">{{ external ? '从模板新建' : '道路模板' }}<select :value="external ? '' : request.parameters.template" @change="changeTemplate"><option v-if="external" disabled value="">保留外部原件</option><option v-for="t in templates" :key="t.id" :value="t.id">{{ t.name }}</option></select></label>
          <template v-if="!external">
          <label v-if="['straight','curve','merge'].includes(request.parameters.template)">长度（米）<input v-model.number="request.parameters.lengthM" type="number" step="1" min="20" max="2000" /></label>
          <label v-if="['curve','roundabout'].includes(request.parameters.template)">半径（米）<input v-model.number="request.parameters.radiusM" type="number" step="1" min="30" max="1000" /></label>
          <label v-if="['cross','t-junction','roundabout'].includes(request.parameters.template)">进口长度（米）<input v-model.number="request.parameters.approachLengthM" type="number" min="20" max="500" /></label>
          <label>单向车道数<input v-model.number="request.parameters.lanesPerDirection" type="number" step="1" min="1" max="3" /></label>
          <label>车道宽（米）<input v-model.number="request.parameters.laneWidthM" type="number" step="0.1" min="2.5" max="5" /></label>
          <label>路肩宽（米）<input v-model.number="request.parameters.shoulderWidthM" type="number" step="0.1" min="0" max="10" /></label>
          <label>人行道宽（米）<input v-model.number="request.parameters.sidewalkWidthM" type="number" step="0.1" min="0" max="10" /></label>
          <label>道路标线<select v-model="request.parameters.marking"><option value="solid">实线</option><option value="broken">虚线</option><option value="none">无标线</option></select></label>
          </template>
          <label>默认路面 μ<input v-model.number="request.roadMu" type="number" step="0.05" min="0.1" max="0.9" /></label>
          <div class="section-head wide"><span>摩擦分段</span><button @click="addSegment" :disabled="!external && !usable">{{ external && !usable ? '填写原件分段' : '添加选中路段' }}</button></div>
          <div v-for="(s,i) in request.segments" :key="i" class="segment wide">
            <label>道路<input v-model="s.roadId" /></label><label>起点（米）<input v-model.number="s.startM" type="number" /></label>
            <label>终点（米）<input v-model.number="s.endM" type="number" /></label><label>μ<input v-model.number="s.roadMu" type="number" step="0.05" min="0.1" max="0.9" /></label>
            <button @click="request.segments.splice(i,1)" aria-label="删除摩擦分段">×</button>
          </div>
          <template v-if="!external">
          <div class="section-head wide"><span>信号灯位置（东、北、上，米；航向为度）</span><button @click="request.parameters.signals.push({ x:0,y:0,z:4,yawDeg:0 })">添加位置</button></div>
          <div v-for="(s,i) in request.parameters.signals" :key="i" class="segment wide signal">
            <label>东<input v-model.number="s.x" type="number" /></label><label>北<input v-model.number="s.y" type="number" /></label>
            <label>高<input v-model.number="s.z" type="number" /></label><label>航向<input v-model.number="s.yawDeg" type="number" min="-180" max="180" /></label>
            <button @click="request.parameters.signals.splice(i,1)" aria-label="删除信号灯位置">×</button>
          </div>
          </template>
          <p class="note wide">路面 μ 是制作设计值。运行时仅能等效换算轮胎摩擦倍率并逐轮回读。地图物理材质和制动距离标定未验。信号位置记录在道路文件中，灯具由资产与场景编排阶段接入。</p>
        </div>
        <div v-else class="empty"><p>{{ error || '正在读取模板…' }}</p><button @click="reconnect" :disabled="connecting">{{ connecting ? '正在连接…' : '重新连接道路服务' }}</button></div>
        <footer><span>{{ external ? '外部原件' : activeTemplate?.name || '' }} · {{ busy ? '正在校验…' : external ? '修改后自动核对' : '修改后自动生成' }}</span><button class="primary" @click="settings = false">查看路网</button></footer>
      </section>
    </div>
  </main>
</template>

<style scoped>
.studio{position:fixed;inset:0;overflow:hidden;font-family:"Microsoft YaHei",system-ui,sans-serif;color:#e8f0f5;background:#0a1721}.floating{background:rgba(12,28,40,.94);border:1px solid #29495b;border-radius:10px;box-shadow:0 14px 45px #0005}.toolbar{position:absolute;top:14px;left:14px;right:14px;min-height:56px;display:flex;align-items:center;padding:8px 16px;gap:13px}h1{font-size:18px;font-weight:600;margin:0}.return{color:#a8c0cc;text-decoration:none;font-size:12px}.divider{height:20px;border-left:1px solid #45606d}.subtitle{color:#8da7b5;font-size:11px}nav{margin-left:auto;display:flex;gap:6px;flex-wrap:wrap}button{border:1px solid #31566c;border-radius:6px;background:#1a3749;color:#e2eef3;padding:8px 11px;cursor:pointer;font:inherit;font-size:11px;white-space:nowrap}button:hover:not(:disabled){background:#24556c}button:disabled{opacity:.42;cursor:not-allowed}.primary{background:#1977a9;border-color:#3c9dcc}.state{position:absolute;left:14px;top:86px;display:flex;align-items:center;gap:9px;padding:9px 12px;font-size:11px;color:#b0c6d0}.dot{width:6px;height:6px;border-radius:50%;background:#6abfa2}.dot.pending{background:#e4b46c}.state span:last-child{color:#809daa}.road-list{position:absolute;right:14px;top:86px;width:270px;padding:15px}.list-title{display:flex;align-items:center;gap:8px;font-size:13px;margin-bottom:10px}.list-title small{color:#8ca3b3}.list-title button{margin-left:auto;padding:5px 8px;background:transparent;border-color:transparent;color:#91c7e4}.road-list select{width:100%}.road-list p{font-size:11px;color:#8da5b4;line-height:1.75;margin:12px 0 0}dl{display:grid;grid-template-columns:76px 1fr;font-size:11px;line-height:1.8;gap:8px;margin:12px 0 0;padding-top:12px;border-top:1px dashed #3d5361}dt{color:#8fa6b6}dd{margin:0}.hash{overflow-wrap:anywhere;color:#a4bdcb}.status{position:absolute;bottom:14px;right:14px;max-width:62%;padding:10px 13px;display:flex;align-items:center;gap:10px;font-size:11px;color:#aac0cc}.failure{position:absolute;top:132px;left:14px;max-width:calc(100% - 380px);padding:11px 15px;border-radius:8px;background:#512a28ed;color:#ffcfbe;font-size:11px;line-height:1.7;z-index:30;overflow-wrap:anywhere}.failure button{margin-left:14px;background:transparent;border-color:transparent}.scrim{position:absolute;inset:0;background:#06111acc;display:flex;align-items:center;justify-content:center;z-index:20}.config{width:680px;max-width:calc(100vw - 32px);max-height:calc(100vh - 40px);display:flex;flex-direction:column}.config>header{display:flex;align-items:flex-start;justify-content:space-between;padding:20px 22px 13px}h2{font-size:17px;margin:0 0 7px}.config header p{font-size:11px;color:#8fa6b6;margin:0}.config header button{background:transparent;border-color:transparent;font-size:22px;padding:0 4px;color:#8fa6b6}.fields{overflow:auto;display:grid;grid-template-columns:1fr 1fr;gap:13px 25px;padding:12px 22px 18px}.fields label{display:flex;align-items:center;justify-content:space-between;font-size:11px;color:#b3c4d0;gap:10px}.wide{grid-column:1/-1}input,select{font:inherit;font-size:11px;background:#172f3e;color:#e9f0f4;border:1px solid #39586a;border-radius:6px;padding:7px;box-sizing:border-box}input{width:100px}select{min-width:100px}.wide>select{width:220px}.section-head{display:flex;justify-content:space-between;align-items:center;font-size:11px;border-top:1px dashed #3d5361;padding-top:14px;margin-top:2px;color:#b3c4d0}.section-head button{background:transparent;border-color:transparent;color:#91c3e5;padding:4px 0}.segment{display:flex;align-items:center;gap:9px}.segment label{flex-direction:column;align-items:flex-start;gap:5px;min-width:0;flex:1}.segment input{width:100%}.segment button{padding:5px 8px;margin-top:18px;background:transparent;border-color:transparent}.note{font-size:10px;color:#8da5b4;line-height:1.8;margin:0;padding-top:4px}.config>footer{display:flex;justify-content:space-between;align-items:center;padding:13px 22px 18px;border-top:1px dashed #3d536155}.config footer span{font-size:10px;color:#8da5b4}.empty{padding:24px;color:#9fb4c1}
@media(max-width:1000px){.subtitle{display:none}.toolbar{gap:7px;padding:9px}.toolbar nav{gap:4px}.road-list{width:225px}.status{max-width:52%}}@media(max-width:720px){.toolbar{flex-wrap:wrap;left:10px;right:10px;top:10px}.toolbar nav{width:100%;margin-left:0;justify-content:flex-end}.state{top:124px;left:10px}.road-list{right:10px;top:172px;width:190px}.fields{gap:11px;grid-template-columns:1fr}.wide{grid-column:auto}.config>header{padding:16px}.failure{left:10px;right:10px;max-width:none;top:auto;bottom:84px}.status{bottom:54px;left:10px;right:10px;max-width:none}.config{max-height:calc(100vh - 24px)}}
</style>
