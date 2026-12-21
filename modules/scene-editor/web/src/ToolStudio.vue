<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref, shallowRef } from 'vue'
import AssetPreview from './AssetPreview.vue'
import BlenderAssetDialog from './BlenderAssetDialog.vue'
import { AssetFailure, assetKindLabels } from './assetTypes'
import type { BlenderCandidate } from './blenderAssets'
import { readOpenTools, registerBlenderCandidate, type OpenTool } from './toolIntegration'

const tools = shallowRef<OpenTool[]>([]), loading = ref(false), making = ref(false), registering = ref(false)
const candidate = shallowRef<BlenderCandidate | null>(null), preview = shallowRef<Uint8Array | null>(null)
const error = ref(''), message = ref('正在核查已配置的开源工具…'), registrationLocked = ref(false), registeredId = ref('')
const identity = reactive({ assetId: '', name: '', blueprintId: '' })
const statusLabels = { ready: '已接入', 'not-configured': '未配置', unavailable: '不可用' }
const sources: Record<OpenTool['id'], string> = {
  roadgen: 'https://github.com/autowarefoundation/roadgen', blender: 'https://www.blender.org',
  scenariogeneration: 'https://github.com/pyoscx/scenariogeneration', esmini: 'https://github.com/esmini/esmini',
}
let statusController: AbortController | undefined, registrationController: AbortController | undefined
let revision = 0, closed = false

async function refreshTools() {
  statusController?.abort(); const controller = statusController = new AbortController(); loading.value = true; error.value = ''
  try {
    const result = await readOpenTools(controller.signal)
    if (closed || controller.signal.aborted) return
    tools.value = result
    message.value = '工具状态已核查。道路生成与资产制作使用各自真实工具链。'
  } catch (cause) {
    if (!closed && !controller.signal.aborted) { tools.value = []; error.value = cause instanceof Error ? cause.message : '工具服务未连接' }
  } finally { if (!closed && !controller.signal.aborted) loading.value = false }
}
async function acceptCandidate(value: BlenderCandidate) {
  const current = ++revision
  making.value = false; error.value = ''; registrationLocked.value = false; registeredId.value = ''
  candidate.value = null; preview.value = null
  try {
    const bytes = new Uint8Array(await value.file.arrayBuffer())
    if (closed || current !== revision) return
    candidate.value = value; preview.value = bytes
    identity.assetId = ''; identity.name = ''; identity.blueprintId = ''
    message.value = '完整候选包已核验。补充资产身份后，由主平台保存原件、完整包并独立读回。'
  } catch { if (!closed && current === revision) error.value = '无法读取候选预览，请重新打开制作流程' }
}
async function register() {
  if (!candidate.value || registering.value || registrationLocked.value) return
  const current = candidate.value, controller = registrationController = new AbortController()
  registering.value = true; error.value = ''; message.value = '正在保存原件、完整候选包及资产版本，写入不会自动重试…'
  try {
    const result = await registerBlenderCandidate(current, { ...identity }, controller.signal)
    if (closed || candidate.value !== current) return
    registeredId.value = result.assetId; registrationLocked.value = true
    message.value = '资产版本、GLB 和完整候选包已由主平台保存并独立读回，可进入资产库核对。'
  } catch (cause) {
    if (!closed && !controller.signal.aborted) {
      error.value = cause instanceof Error ? cause.message : '资产登记未完成'
      registrationLocked.value = cause instanceof AssetFailure && cause.outcomeUnknown
      message.value = registrationLocked.value ? '写入结果待核对，已锁定重复提交' : '登记未完成，请检查资料或主平台权限'
    }
  } finally { registering.value = false }
}
onMounted(() => void refreshTools())
onBeforeUnmount(() => { closed = true; revision++; statusController?.abort(); registrationController?.abort() })
</script>

<template>
  <main class="tool-studio">
    <header class="top"><a href="/">〈 场景编辑</a><h1>开源制作工具</h1><nav><a href="/roads">道路制作</a><a href="/compose">场景编排</a><a href="/assets">资产库</a></nav><button :disabled="loading" @click="refreshTools">{{ loading ? '正在核查' : '刷新工具状态' }}</button></header>
    <section class="tools" aria-label="开源工具状态">
      <article v-for="tool in tools" :key="tool.id" class="tool-card"><div><a :href="sources[tool.id]" target="_blank" rel="noreferrer">{{ tool.name }}</a><span :class="['tool-status', tool.status]">{{ statusLabels[tool.status] }}</span></div><p>{{ tool.version || '版本未确认' }} · {{ tool.license }}</p><small>{{ tool.detail }}</small><a v-if="tool.id === 'roadgen'" class="tool-entry" href="/roads">进入道路生成与几何编辑 →</a></article>
      <p v-if="!tools.length && !loading" class="empty">工具服务尚未返回可核验状态</p>
    </section>
    <section class="workspace">
      <article class="panel authoring"><p class="eyebrow">BLENDER · 审核配置制作</p><h2>车辆、行人和交通灯</h2><p>选择服务端已审核的制作配置及对应 GLB / FBX 原件。沿用分件、绑骨、材质、碰撞检查和双格式复读，生成包含 GLB、FBX、清单与报告的完整候选包。</p><button class="primary" :disabled="registering" @click="making = true">打开 Blender 资产制作</button><p class="boundary">原件上限 16 MiB，完整包上限 64 MiB。任意模型须先完成部件、坐标和许可审核。当前通用转换和障碍物制作未开放。</p></article>
      <article class="panel authoring"><p class="eyebrow">ROADGEN · 场景编排</p><h2>从真实道路组织场景</h2><p>道路页支持六类模板参数和尺寸控制点编辑。校验后的真实 OpenDRIVE 可交接到编排画布，再放置已登记资产。</p><div class="links"><a href="/roads">进入道路制作 →</a><a href="/compose">进入场景编排 →</a><a href="/assets">管理车辆和资产 →</a></div><p class="boundary">道路与模型预览不表示 CARLA 已加载。车辆蓝图、动力学效果和引擎回读须另行核验。</p></article>
    </section>
    <section v-if="candidate" class="candidate-panel panel">
      <AssetPreview :bytes="preview" class="candidate-preview" />
      <div class="registration"><h2>登记制作候选</h2><dl><dt>制作类型</dt><dd>{{ assetKindLabels[candidate.document.kind] }}</dd><dt>许可</dt><dd>{{ candidate.document.license.name }}</dd><dt>包摘要</dt><dd class="hash">{{ candidate.packageSha256 }}</dd></dl><fieldset :disabled="registering || registrationLocked"><label>中文名称<input v-model="identity.name" maxlength="128" /></label><label>资产编号<input v-model="identity.assetId" maxlength="128" /></label><label>目标蓝图标识<input v-model="identity.blueprintId" maxlength="128" placeholder="待引擎核验的蓝图标识" /></label></fieldset><button class="primary" :disabled="registering || registrationLocked" @click="register">{{ registering ? '正在保存并核对…' : registeredId ? '已登记并核对' : '保存到主平台资产库' }}</button><a v-if="registrationLocked" class="tool-entry" href="/assets">进入资产库核对 →</a><p class="boundary">许可、来源、尺寸和碰撞证据沿用完整制作包。未接入的车辆物理参数保持未接入，不根据外观推定数值。</p></div>
    </section>
    <footer><span role="status">{{ message }}</span><p v-if="error" role="alert">{{ error }}</p></footer>
    <BlenderAssetDialog v-if="making" @close="making = false" @register="acceptCandidate" />
  </main>
</template>

<style scoped>
.tool-studio{min-height:100dvh;box-sizing:border-box;background:#09131d;color:#e8f2f7;font-family:"Microsoft YaHei",system-ui,sans-serif;padding:24px clamp(16px,3vw,48px)}.top,.tools,.workspace,.candidate-panel,footer{width:min(1440px,100%);margin-left:auto;margin-right:auto}.top{min-height:58px;margin-bottom:18px;display:flex;align-items:center;gap:18px}.top h1{font-size:21px;margin:0}.top>a,.top nav a{color:#b7cfdb;text-decoration:none;font-size:13px}.top nav{display:flex;gap:18px}.top>button{margin-left:auto}button{background:#1a3546;color:#e9f2f6;border:1px solid #31566b;padding:9px 13px;border-radius:7px;cursor:pointer;font:inherit;font-size:12px}button:hover:not(:disabled){background:#24516a}button:disabled{opacity:.45;cursor:default}.primary{background:#1977a9;border-color:#3b9ccc;margin-top:10px}.tools{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-bottom:20px}.tool-card,.panel{background:#102431;border:1px solid #29495b;border-radius:10px;box-sizing:border-box}.tool-card{padding:16px}.tool-card>div{display:flex;justify-content:space-between;gap:10px}.tool-card>div>a{color:#d8edf6;text-decoration:none;font-size:14px}.tool-status{color:#efd08b;font-size:10px;white-space:nowrap}.tool-status.ready{color:#9ae0bd}.tool-status.unavailable{color:#f3b1a8}.tool-card p,.tool-card small{font-size:11px;color:#91adbb;line-height:1.7}.tool-entry,.links a{display:block;margin-top:10px;color:#79c4e8;text-decoration:none;font-size:12px}.workspace{display:grid;grid-template-columns:1fr 1fr;gap:16px}.panel{padding:24px}.eyebrow{font-size:11px;color:#6eb9de;letter-spacing:.08em}h2{font-size:19px;margin:8px 0 14px}.authoring>p:not(.eyebrow){font-size:13px;color:#a5bdc9;line-height:1.9}.boundary{color:#d1b58c!important;font-size:11px!important;line-height:1.8;border-top:1px dashed #345264;padding-top:14px;margin-top:20px}.links{display:flex;flex-wrap:wrap;gap:20px}.candidate-panel{margin-top:18px;display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:24px}.candidate-preview{min-height:400px;height:100%}.registration dl{display:grid;grid-template-columns:68px minmax(0,1fr);gap:10px;font-size:11px;color:#91adbb}.registration dd{margin:0;color:#c0d3de}.hash{overflow-wrap:anywhere;font-size:10px}fieldset{border:0;padding:0;margin:16px 0;display:grid;gap:12px}label{display:grid;gap:7px;color:#a4bdca;font-size:12px}input{min-width:0;background:#172f3e;color:#e9f0f4;border:1px solid #39586a;border-radius:6px;padding:9px;font:inherit}footer{padding-top:20px;font-size:12px;color:#9eb8c6;line-height:1.8}footer p[role=alert]{color:#ffcec0}.empty{font-size:12px;color:#91adbb}@media(max-width:1000px){.tools{grid-template-columns:repeat(2,minmax(0,1fr))}.candidate-panel{grid-template-columns:1fr 300px}.top{flex-wrap:wrap}}@media(max-width:720px){.workspace,.candidate-panel{grid-template-columns:1fr}.top nav{width:100%;order:3}.panel{padding:18px}.candidate-preview{height:300px;min-height:300px}.tools{grid-template-columns:1fr 1fr}.tool-card{padding:12px}.tool-card>div{flex-wrap:wrap}}
</style>