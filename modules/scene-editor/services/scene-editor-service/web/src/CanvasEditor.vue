<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import Scene3D from './Scene3D.vue'
import { addParticipant, defaultScene, removeParticipant,
  toPipelineScenario, toRoadGenerate, toScenarioCreate, type CanvasParticipant } from './canvasModel'
// Self-developed canvas (B route): participant pose editing on a metre grid.
// Road geometry is referenced by map (.xodr), not drawn here — stated in UI.
const scene = reactive(defaultScene())
const selectedId = ref('ego')
const status = ref('画布就绪。道路几何引用地图文件，本画布编辑参与者位姿。')
const busy = ref(false)
const selected = computed(() =>
  scene.participants.find((p) => p.id === selectedId.value))
async function call(path: string, init: RequestInit) {
  busy.value = true
  try {
    const r = await fetch(path, init)
    const text = await r.text()
    let data: any = text
    try { data = JSON.parse(text) } catch { /* xml */ }
    return { ok: r.ok, status: r.status, data, text }
  } catch { return { ok: false, status: 0, data: null, text: '' } }
  finally { busy.value = false }
}
let lastXosc = ''
async function generate() {
  const r = await call('/api/v1/scene-pipeline/export-xosc', {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ scenario: toPipelineScenario(scene) }) })
  if (r.ok) { lastXosc = r.text
    status.value = `已生成 OpenSCENARIO 1.0 标准文件（${r.text.length} 字节）。` }
  else status.value = r.status === 501
    ? '生成未接入：scenariogeneration 未安装。'
    : `生成失败（${r.status || '服务未连接'}）。`
}
async function validate() {
  if (!lastXosc) await generate()
  if (!lastXosc) return
  const r = await call('/api/v1/scene-pipeline/validate-xosc',
    { method: 'POST', body: lastXosc })
  status.value = r.ok
    ? (r.data.fullyValidated
      ? `esmini 校验${r.data.passed ? '通过' : '未通过'}。`
      : '结构与 1.0 子集校验完成；esmini 未接入，不计完全通过。')
    : `校验失败（${r.status || '服务未连接'}）。`
}
async function execute() {
  if (!lastXosc) await generate()
  if (!lastXosc) return
  const r = await call('/api/v1/scene-pipeline/execute-xosc',
    { method: 'POST', body: lastXosc })
  status.value = r.status === 501
    ? '执行未接入：ScenarioRunner 未部署，未伪造运行。'
    : r.ok ? `ScenarioRunner 已执行，退出码 ${r.data.exitCode}。`
    : `执行被拒绝（${r.status}）：${r.data?.detail || ''}`
}
async function generateRoad() {
  scene.roadMu = scene.road.roadMu
  const r = await call('/api/v1/scene-pipeline/generate-road', {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify(toRoadGenerate(scene)) })
  status.value = r.ok
    ? `道路已生成并离线校验通过：${r.data.roads} 条道路，路面 μ=${r.data.roadMu}（运行时等效换算轮胎倍率），SHA ${String(r.data.sha256).slice(0, 8)}。CARLA 真机加载未验。`
    : `道路生成失败（${r.status || '服务未连接'}）：${r.data?.message || ''}`
}
async function save() {
  const r = await call('/api/v1/scenarios', {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify(toScenarioCreate(scene, new Date().toISOString())) })
  status.value = r.ok ? '已保存到主平台场景库。'
    : `保存失败（${r.status || '场景库未连接'}）：${r.data?.message || ''}`
}
</script>
<template>
  <main class="wrap">
    <Scene3D :scene="scene" :selected-id="selectedId"
      @select="selectedId = $event" @status="status = $event" />
    <header class="panel topbar">
      <div class="title">
        <h1>场景编辑 · 自研三维画布</h1>
        <span class="sub">编辑 → 生成 1.0 标准文件 → esmini 校验 → ScenarioRunner 执行</span>
      </div>
      <div class="bar">
        <label>场景名 <input v-model="scene.name" class="w-name" /></label>
        <label>地图 <input v-model="scene.mapId" class="w-map" /></label>
        <label>天气 <select v-model="scene.weather">
          <option value="clear">晴</option><option value="rain">雨</option>
          <option value="fog">雾</option></select></label>
        <label>时长(秒) <input v-model.number="scene.durationS" type="number" min="1" class="w-num" /></label>
        <button @click="selectedId = addParticipant(scene).id">添加车辆</button>
        <button :disabled="!selected || selected.role === 'ego'"
          @click="selected && removeParticipant(scene, selected.id)">删除选中</button>
      </div>
    </header>
    <aside v-if="selected" class="panel insp">
      <h2>{{ selected.name }}{{ selected.role === 'ego' ? '（主车）' : '' }}</h2>
      <label>名称 <input v-model="selected.name" /></label>
      <label>X(米) <input v-model.number="selected.x" type="number" step="0.5" /></label>
      <label>Y(米) <input v-model.number="selected.y" type="number" step="0.5" /></label>
      <label>航向(度) <input v-model.number="selected.yawDeg" type="number" step="5" /></label>
      <label>速度(米/秒) <input v-model.number="selected.speedMps" type="number" min="0" /></label>
      <p class="hint">拖动三维车辆改位置，拖空白旋转视角，滚轮缩放。道路与街景为编辑参照（路边停放车辆不可编辑），几何引用地图 .xodr。</p>
    </aside>
    <aside class="panel roadpanel">
      <h2>道路制作</h2>
      <a class="road-entry" href="/roads">打开真实道路制作</a>
      <p class="hint">六种 roadgen 模板、OpenDRIVE 导入、真实路网预览与主平台原件读回。当前画布仍为旧兼容编辑入口，完整制作文档将由编排画布接入。</p>
      <details><summary>旧版模板兼容</summary>
      <label>模板 <select v-model="scene.road.template">
        <option value="straight">直路</option><option value="curve">弯路</option>
        <option value="cross">十字路口</option></select></label>
      <label v-if="scene.road.template !== 'cross'">长度(米)
        <input v-model.number="scene.road.lengthM" type="number" min="20" max="2000" /></label>
      <label v-if="scene.road.template === 'curve'">半径(米)
        <input v-model.number="scene.road.radiusM" type="number" min="30" max="1000" /></label>
      <label v-if="scene.road.template === 'cross'">进口长度(米)
        <input v-model.number="scene.road.approachLengthM" type="number" min="20" max="500" /></label>
      <label>车道宽(米) <input v-model.number="scene.road.laneWidthM" type="number" step="0.1" min="2.5" max="5" /></label>
      <label v-if="scene.road.template !== 'cross'">单向车道数
        <input v-model.number="scene.road.lanesPerDirection" type="number" min="1" max="3" /></label>
      <label>路面摩擦 μ <input v-model.number="scene.road.roadMu" type="number" step="0.05" min="0.1" max="0.9" /></label>
      <button :disabled="busy" @click="generateRoad">生成旧版道路文件</button>
      </details>
    </aside>
    <footer class="panel bottombar">
      <button :disabled="busy" @click="save">保存场景库</button>
      <button :disabled="busy" @click="generate">生成标准文件</button>
      <button :disabled="busy" @click="validate">校验</button>
      <button :disabled="busy" @click="execute">执行</button>
      <a href="/pipeline">管线状态</a>
      <span class="status">{{ status }}</span>
    </footer>
  </main>
</template>
<style scoped>
.wrap{position:fixed;inset:0;overflow:hidden;font-family:system-ui;color:#eef3ee;background:#0b1120}
.panel{position:absolute;z-index:5;background:rgba(13,20,26,.72);backdrop-filter:blur(14px);
  border:1px solid rgba(255,255,255,.14);border-radius:14px;box-shadow:0 10px 34px rgba(0,0,0,.35)}
.topbar{top:14px;left:14px;right:14px;display:flex;align-items:center;gap:22px;
  padding:10px 18px;flex-wrap:wrap}
.title{display:flex;align-items:baseline;gap:14px;flex:none}
h1{font-size:19px;margin:0;letter-spacing:.02em}
.sub{color:#a9bcc2;font-size:13px;white-space:nowrap}
.bar{display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin-left:auto}
label{display:flex;gap:7px;align-items:center;font-size:13px;color:#c8d6d2;white-space:nowrap}
input,select{padding:5px 8px;border:1px solid rgba(255,255,255,.22);border-radius:7px;
  background:rgba(255,255,255,.92);color:#17211a;font-size:13px}
.w-name{width:128px}.w-map{width:76px}.w-num{width:58px}
button{padding:6px 15px;border:0;border-radius:8px;background:#0d7a43;color:#fff;
  cursor:pointer;font-size:13.5px;white-space:nowrap}
button:hover:not(:disabled){background:#0a6a3a}
button:disabled{background:rgba(157,179,164,.55);cursor:not-allowed}
.insp{top:86px;right:14px;width:248px;padding:16px 18px;display:flex;
  flex-direction:column;gap:11px}
.insp h2,.roadpanel h2{font-size:16px;margin:0}
.roadpanel{top:86px;left:14px;width:248px;padding:16px 18px;display:flex;flex-direction:column;gap:11px}
.roadpanel label{justify-content:space-between}
.roadpanel input,.roadpanel select{width:118px}
.insp label{justify-content:space-between}
.insp input{width:128px}
.bottombar{left:14px;right:14px;bottom:14px;display:flex;align-items:center;gap:12px;
  padding:10px 18px;flex-wrap:wrap}
.bottombar a{color:#7dd3a8;font-size:13.5px}
.status{color:#c8d6d2;font-size:13px;margin-left:8px}
.hint{color:#9fb4ac;font-size:12.5px;line-height:1.55;margin:4px 0 0}
@media (max-width:1100px){.sub{display:none}.insp{top:auto;bottom:76px}}
</style>
