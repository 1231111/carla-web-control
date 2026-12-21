<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import RoadViewport from './RoadViewport.vue'
import { resizeFromHandle, roadCall, type RoadArtifact, type RoadRequest, type RoadTemplate } from './roads'

const templates = ref<RoadTemplate[]>([]), request = ref<RoadRequest | null>(null)
const artifact = ref<RoadArtifact | null>(null), settings = ref(true), details = ref(false)
const message = ref('正在读取道路工具契约…'), error = ref(''), busy = ref(false), storing = ref(false)
const selectedRoad = ref(''), appliedKey = ref(''), importInput = ref<HTMLInputElement>()
let timer: ReturnType<typeof setTimeout> | undefined, disposed = false, rerun = false
let controller: AbortController | undefined
const stale = computed(() => !!request.value && JSON.stringify(request.value) !== appliedKey.value)
const usable = computed(() => artifact.value?.validation.passed && !stale.value && !busy.value)
const activeTemplate = computed(() => templates.value.find(t => t.id === request.value?.parameters.template))
const selected = computed(() => artifact.value?.preview.roads.find(r => r.id === selectedRoad.value))

function choose(id: string) {
  const entry = templates.value.find(t => t.id === id)
  if (entry) request.value = structuredClone(entry.defaults)
}
function changeTemplate(event: Event) { choose((event.target as HTMLSelectElement).value) }
async function generate() {
  if (!request.value || disposed) return
  if (busy.value) { rerun = true; return }
  busy.value = true; error.value = ''; rerun = false
  const input = structuredClone(request.value), key = JSON.stringify(input)
  controller = new AbortController()
  message.value = '正在生成并校验真实路网…'
  try {
    const result = await roadCall<RoadArtifact>('/generate', input, controller.signal)
    if (disposed) return
    artifact.value = result; appliedKey.value = key
    if (!result.validation.passed) throw new Error('道路未通过校验，禁止保存和导出')
    selectedRoad.value = result.preview.roads[0]?.id || ''
    message.value = `已校验 ${result.validation.roads} 条道路、${result.validation.connections} 个连接。尚未保存原件，CARLA 加载未验。`
  } catch (e) {
    if (!disposed) { error.value = e instanceof Error ? e.message : '道路生成失败'; message.value = '生成未通过，未创建可用场景。' }
  } finally {
    busy.value = false
    if (rerun && !disposed) { rerun = false; void generate() }
  }
}
watch(request, () => {
  clearTimeout(timer)
  if (!request.value) return
  if (busy.value) { rerun = true; return }
  // Debounce typing only; generation completion, not elapsed time, decides readiness.
  timer = setTimeout(() => { void generate() }, 350)
}, { deep: true })
function resize(handle: 'length' | 'radius' | 'approach', value: number) {
  if (request.value) request.value = resizeFromHandle(request.value, handle, value)
}
function addSegment() {
  if (!request.value) return
  const road = selected.value || artifact.value?.preview.roads[0]
  if (!road) { error.value = '请先生成并选择道路，再添加摩擦分段'; return }
  request.value.segments.push({ roadId: road.id, startM: 0, endM: Math.round(road.lengthM * 100) / 100, roadMu: request.value.roadMu })
}
async function store() {
  if (!usable.value || !artifact.value) return
  storing.value = true; error.value = ''
  try {
    const result = await roadCall<{ storageVerified: boolean }>('/store', { xodr: artifact.value.xodr, road: artifact.value.road })
    artifact.value.storageVerified = result.storageVerified
    message.value = '主平台原件已保存并逐字节读回核验。此操作未创建场景或加载引擎。'
  } catch (e) { error.value = e instanceof Error ? e.message : '原件保存失败，禁止自动重发' }
  finally { storing.value = false }
}
function download(text: string, file: string, type = 'application/xml') {
  const url = URL.createObjectURL(new Blob([text], { type })), link = document.createElement('a')
  link.href = url; link.download = file; link.click(); URL.revokeObjectURL(url)
}
async function exportRoad() {
  if (!usable.value || !artifact.value) return
  storing.value = true; error.value = ''
  try {
    const response = await fetch('/api/v1/scene-editor/roads/export', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ xodr: artifact.value.xodr, road: artifact.value.road }),
    })
    if (!response.ok) { const result = await response.json(); throw new Error(result.message || '导出校验失败') }
    download(await response.text(), `道路-${artifact.value.sha256.slice(0, 12)}.xodr`)
  } catch (e) { error.value = e instanceof Error ? e.message : '道路导出失败' }
  finally { storing.value = false }
}
async function importRoad(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file || !request.value) return
  if (!file.name.toLowerCase().endsWith('.xodr') || file.size > 2 * 1024 * 1024) {
    error.value = '请选择不超过 2 MiB 的 OpenDRIVE 原件'; return
  }
  if (busy.value) { error.value = '当前生成未结束，请结束后再导入'; return }
  busy.value = true; error.value = ''; clearTimeout(timer)
  const key = JSON.stringify(request.value)
  try {
    const result = await roadCall<RoadArtifact>('/import', {
      xodr: await file.text(), roadMu: request.value.roadMu, segments: request.value.segments,
    })
    artifact.value = result; appliedKey.value = key
    selectedRoad.value = result.preview.roads[0]?.id || ''
    message.value = '外部道路原件已校验。主摩擦及分段须与文件一致；引擎加载未验。'
  } catch (e) { error.value = e instanceof Error ? e.message : '道路导入失败' }
  finally { busy.value = false; (event.target as HTMLInputElement).value = '' }
}
onMounted(async () => {
  try {
    const result = await roadCall<{ templates: RoadTemplate[] }>('/templates')
    if (disposed) return
    templates.value = result.templates
    if (!templates.value.length) throw new Error('未登记道路模板')
    choose(templates.value[0]!.id)
  } catch (e) { error.value = e instanceof Error ? e.message : '道路服务不可用' }
})
onBeforeUnmount(() => { disposed = true; clearTimeout(timer); controller?.abort() })
</script>

<template>
  <main class="studio">
    <RoadViewport :preview="artifact?.preview || null" :request="request" :stale="stale"
      @resize="resize" @road="selectedRoad = $event" />
    <header class="floating toolbar">
      <a href="/" class="return">〈 场景编辑</a><span class="divider" />
      <h1>道路制作</h1><span class="subtitle">OpenDRIVE 1.6</span>
      <nav><button @click="settings = true">道路参数</button><button @click="importInput?.click()" :disabled="busy">导入原件</button>
        <button :disabled="!usable || storing" @click="exportRoad">导出道路</button>
        <button :disabled="!usable || storing" class="primary" @click="store">保存主平台原件</button></nav>
      <input ref="importInput" type="file" accept=".xodr" hidden @change="importRoad" />
    </header>
    <div class="floating state" role="status"><span class="dot" :class="{ pending: busy || stale }" />
      <span>{{ busy ? '生成与校验中' : stale ? '参数已变化，当前为上版预览' : artifact ? '几何校验通过' : '尚无道路产物' }}</span>
      <span v-if="artifact?.sourceToolVersion">{{ artifact.sourceTool }} {{ artifact.sourceToolVersion }}</span>
    </div>
    <aside v-if="artifact" class="floating road-list">
      <div class="list-title">路段 <small>{{ artifact.preview.roads.length }}</small><button @click="details = !details">{{ details ? '收起详情' : '查看详情' }}</button></div>
      <select v-model="selectedRoad" aria-label="选择道路"><option v-for="road in artifact.preview.roads" :key="road.id" :value="road.id">道路 {{ road.id }} · {{ road.lengthM.toFixed(1) }} 米</option></select>
      <dl v-if="details && selected"><dt>机动车道</dt><dd>{{ selected.lanes.filter(l => l.type === 'driving').length }} 条</dd>
        <dt>连接路口</dt><dd>{{ selected.junctionId === '-1' ? '普通路段' : selected.junctionId }}</dd>
        <dt>文件摘要</dt><dd class="hash">{{ artifact.sha256 }}</dd>
        <dt>主平台存储</dt><dd>{{ artifact.storageVerified ? '已读回核验' : '未保存' }}</dd>
        <dt>引擎加载</dt><dd>未验</dd></dl>
      <p>蓝色中心线与圆点为制作辅助。拖动圆点调整模板尺寸，旋转拖动空白，滚轮缩放。</p>
    </aside>
    <footer class="floating status"><span>{{ message }}</span><button v-if="error && request" :disabled="busy" @click="generate">重新生成</button></footer>
    <div v-if="error" class="failure" role="alert">{{ error }}<button @click="error = ''" aria-label="关闭错误提示">×</button></div>
    <div v-if="settings" class="scrim" @click.self="settings = false">
      <section class="config floating" role="dialog" aria-modal="true" aria-labelledby="road-config-title" @keydown.esc="settings = false">
        <header><div><h2 id="road-config-title">道路参数</h2><p>参数变化后重新生成真实几何并校验，原件保存到主平台。</p></div><button @click="settings = false" aria-label="关闭道路参数">×</button></header>
        <div v-if="request" class="fields">
          <label class="wide">道路模板<select :value="request.parameters.template" @change="changeTemplate"><option v-for="t in templates" :key="t.id" :value="t.id">{{ t.name }}</option></select></label>
          <label v-if="['straight','curve','merge'].includes(request.parameters.template)">长度（米）<input v-model.number="request.parameters.lengthM" type="number" step="1" min="20" max="2000" /></label>
          <label v-if="['curve','roundabout'].includes(request.parameters.template)">半径（米）<input v-model.number="request.parameters.radiusM" type="number" step="1" min="30" max="1000" /></label>
          <label v-if="['cross','t-junction','roundabout'].includes(request.parameters.template)">进口长度（米）<input v-model.number="request.parameters.approachLengthM" type="number" min="20" max="500" /></label>
          <label>单向车道数<input v-model.number="request.parameters.lanesPerDirection" type="number" step="1" min="1" max="3" /></label>
          <label>车道宽（米）<input v-model.number="request.parameters.laneWidthM" type="number" step="0.1" min="2.5" max="5" /></label>
          <label>路肩宽（米）<input v-model.number="request.parameters.shoulderWidthM" type="number" step="0.1" min="0" max="10" /></label>
          <label>人行道宽（米）<input v-model.number="request.parameters.sidewalkWidthM" type="number" step="0.1" min="0" max="10" /></label>
          <label>道路标线<select v-model="request.parameters.marking"><option value="solid">实线</option><option value="broken">虚线</option><option value="none">无标线</option></select></label>
          <label>默认路面 μ<input v-model.number="request.roadMu" type="number" step="0.05" min="0.1" max="0.9" /></label>
          <div class="section-head wide"><span>摩擦分段</span><button @click="addSegment" :disabled="!artifact">添加选中路段</button></div>
          <div v-for="(s,i) in request.segments" :key="i" class="segment wide">
            <label>道路<input v-model="s.roadId" /></label><label>起点（米）<input v-model.number="s.startM" type="number" /></label>
            <label>终点（米）<input v-model.number="s.endM" type="number" /></label><label>μ<input v-model.number="s.roadMu" type="number" step="0.05" min="0.1" max="0.9" /></label>
            <button @click="request.segments.splice(i,1)" aria-label="删除摩擦分段">×</button>
          </div>
          <div class="section-head wide"><span>信号灯位置（东、北、上，米；航向为度）</span><button @click="request.parameters.signals.push({ x:0,y:0,z:4,yawDeg:0 })">添加位置</button></div>
          <div v-for="(s,i) in request.parameters.signals" :key="i" class="segment wide signal">
            <label>东<input v-model.number="s.x" type="number" /></label><label>北<input v-model.number="s.y" type="number" /></label>
            <label>高<input v-model.number="s.z" type="number" /></label><label>航向<input v-model.number="s.yawDeg" type="number" min="-180" max="180" /></label>
            <button @click="request.parameters.signals.splice(i,1)" aria-label="删除信号灯位置">×</button>
          </div>
          <p class="note wide">路面 μ 是制作设计值。运行时仅能等效换算轮胎摩擦倍率并逐轮回读；地图物理材质和制动距离标定未验。信号位置记录在道路文件中，灯具 Actor 由资产与场景编排阶段接入。</p>
        </div>
        <p v-else class="empty">{{ error || '正在读取模板…' }}</p>
        <footer><span>{{ activeTemplate?.name || '' }} · {{ busy ? '正在生成…' : '修改后自动生成' }}</span><button class="primary" @click="settings = false">查看路网</button></footer>
      </section>
    </div>
  </main>
</template>

<style scoped>
.studio{position:fixed;inset:0;overflow:hidden;font-family:"Microsoft YaHei",system-ui,sans-serif;color:#e8f0f5;background:#162228}
.floating{background:rgba(15,26,36,.83);backdrop-filter:blur(20px);border-radius:14px;box-shadow:0 12px 50px #0003}
.toolbar{position:absolute;top:20px;left:22px;right:22px;min-height:58px;display:flex;align-items:center;padding:0 18px;gap:14px}
h1{font-size:18px;font-weight:600;margin:0}.return{color:#a8bbc8;text-decoration:none;font-size:13px}.divider{height:20px;border-left:1px solid #4a5e6b}.subtitle{color:#8fa6b6;font-size:12px}
nav{margin-left:auto;display:flex;gap:8px}button{border:0;border-radius:7px;background:#2b3c49;color:#dfeaf0;padding:8px 12px;cursor:pointer;font:inherit;font-size:12px;white-space:nowrap}button:hover{background:#3a5265}button:disabled{opacity:.4;cursor:not-allowed}.primary{background:#2673b4;color:white}.primary:hover{background:#3287cb}
.state{position:absolute;left:24px;top:94px;display:flex;align-items:center;gap:10px;padding:10px 14px;font-size:12px;color:#b4c6d2}.dot{width:6px;height:6px;border-radius:50%;background:#6abfa2}.dot.pending{background:#e4b46c}.state span:last-child{color:#7f9baa}
.road-list{position:absolute;right:24px;top:94px;width:260px;padding:16px}.list-title{display:flex;align-items:center;gap:8px;font-size:13px;margin-bottom:12px}.list-title small{color:#8ca3b3}.list-title button{margin-left:auto;padding:5px 8px;background:transparent;color:#90bbd9}.road-list select{width:100%}.road-list p{font-size:11px;color:#8da5b4;line-height:1.8;margin:12px 0 0}dl{display:grid;grid-template-columns:76px 1fr;font-size:11px;line-height:1.8;gap:8px;margin:12px 0 0;padding-top:12px;border-top:1px dashed #3d5361}dt{color:#8fa6b6}dd{margin:0}.hash{overflow-wrap:anywhere;color:#a4bdcb}
.status{position:absolute;bottom:22px;right:24px;max-width:65%;padding:10px 14px;display:flex;align-items:center;gap:12px;font-size:12px;color:#aac0cc}.failure{position:absolute;top:142px;left:24px;max-width:calc(100% - 380px);padding:12px 18px;border-radius:10px;background:#502925ed;color:#ffcfb9;font-size:12px;line-height:1.7;z-index:30;overflow-wrap:anywhere}.failure button{margin-left:15px;background:transparent}
.scrim{position:absolute;inset:0;background:#07101b5c;display:flex;align-items:center;justify-content:center;z-index:20}.config{width:680px;max-width:calc(100vw - 40px);max-height:calc(100vh - 64px);display:flex;flex-direction:column}.config>header{display:flex;align-items:flex-start;justify-content:space-between;padding:22px 24px 14px}h2{font-size:18px;margin:0 0 8px}.config header p{font-size:12px;color:#8fa6b6;margin:0}.config header button{background:transparent;font-size:22px;padding:0 4px;color:#8fa6b6}.fields{overflow:auto;display:grid;grid-template-columns:1fr 1fr;gap:14px 28px;padding:12px 24px 20px}.fields label{display:flex;align-items:center;justify-content:space-between;font-size:12px;color:#b3c4d0;gap:10px}.wide{grid-column:1/-1}input,select{font:inherit;font-size:12px;background:#223644;color:#e9f0f4;border:1px solid #3b5362;border-radius:6px;padding:7px 9px;box-sizing:border-box}input{width:100px}select{min-width:100px}.wide>select{width:220px}.section-head{display:flex;justify-content:space-between;align-items:center;font-size:12px;border-top:1px dashed #3d5361;padding-top:16px;margin-top:2px;color:#b3c4d0}.section-head button{background:transparent;color:#91c3e5;padding:4px 0}.segment{display:flex;align-items:center;gap:10px}.segment label{flex-direction:column;align-items:flex-start;gap:5px;min-width:0;flex:1}.segment input{width:100%}.segment button{padding:5px 8px;margin-top:18px;background:transparent}.note{font-size:11px;color:#8da5b4;line-height:1.8;margin:0;padding-top:4px}.config>footer{display:flex;justify-content:space-between;align-items:center;padding:14px 24px 20px;border-top:1px dashed #3d536155}.config footer span{font-size:11px;color:#8da5b4}.empty{padding:24px;color:#9fb4c1}
@media(max-width:1000px){.subtitle{display:none}.toolbar{gap:8px;padding:10px}.toolbar nav{gap:4px}.road-list{width:210px}.status{max-width:52%}}
@media(max-width:720px){.toolbar{flex-wrap:wrap;left:12px;right:12px;top:12px}.toolbar nav{width:100%;margin-left:0;justify-content:flex-end}.state{top:128px;left:12px}.road-list{right:12px;top:180px;width:180px}.fields{gap:12px;grid-template-columns:1fr}.wide{grid-column:auto}.config>header{padding:18px}.failure{left:12px;right:12px;max-width:none;top:auto;bottom:90px}.status{bottom:60px;left:12px;right:12px;max-width:none}.view-tools{bottom:10px}.config{max-height:calc(100vh - 32px)}}
</style>
