<template>
  <header class="topbar" data-testid="workstation-topbar">
    <div class="brand">
      AW-HIL <AwStatusTag :status="sim.isCarla ? 'info' : 'warning'" :label="sim.brandTag" />
    </div>
    <div class="scenario" data-testid="topbar-scene">
      {{ ws.sceneName }} · Town03 Demo
      <span class="muted">{{ ws.sceneVersion }}</span>
    </div>
    <AwStatusTag
      :status="ws.dirty ? 'warning' : 'success'"
      :label="ws.dirty ? '未保存更改' : '已保存'"
      data-testid="topbar-save-status"
    />
    <div class="engine" data-testid="topbar-engine">
      Engine: <b>{{ sim.engineLabel }}</b> · {{ sim.wsOpen ? 'WS live' : 'WS down — polling' }}
    </div>
    <!-- P13：Run 状态与绑定版本（无 Run 时明确显示“未创建 Run”；Demo 标“演示”）。 -->
    <div class="run-chip" data-testid="topbar-run">
      <template v-if="sim.runRecord">
        Run: <AwStatusTag :status="runTagStatus" :label="sim.runStateText" />
        <span class="muted">{{ sim.runBindingLabel }}</span>
        <AwStatusTag v-if="sim.isDemoRun" status="warning" label="演示" />
      </template>
      <span v-else class="muted">未创建 Run</span>
    </div>
    <div class="clock" data-testid="topbar-fps">
      FPS {{ sim.fps }}<span v-if="sim.fpsMin"> (min {{ sim.fpsMin }})</span>
      <span v-if="sim.fpsLow" class="fps-low"> · 偏低</span>
      · Sim {{ sim.simTime.toFixed(1) }}s
    </div>
    <div class="actions">
      <!-- P12：场景保存入口（保存/另存为/打开/版本/导出/导入）。 -->
      <AwButton size="small" variant="primary" :loading="ws.saving" data-testid="topbar-save" @click="onSave">
        保存
      </AwButton>
      <AwButton size="small" :loading="ws.saving" data-testid="topbar-save-as" @click="onOpenSaveAs">
        另存为
      </AwButton>
      <AwButton size="small" data-testid="topbar-open" @click="openOpenDialog">打开</AwButton>
      <AwButton size="small" data-testid="topbar-versions" @click="openVersionDialog">版本</AwButton>
      <AwButton size="small" :loading="ws.saving" data-testid="topbar-export" @click="onExport">导出</AwButton>
      <AwButton size="small" :loading="ws.saving" data-testid="topbar-import" @click="triggerImport">导入</AwButton>
      <input
        ref="fileInput"
        type="file"
        accept="application/json,.json"
        hidden
        aria-label="导入场景 JSON 文件"
        @change="onImportFile"
      />
      <AwButton size="small" aria-label="全屏" @click="toggleFullscreen">Fullscreen</AwButton>
      <AwButton size="small" aria-label="退出工作站" @click="onExit">退出</AwButton>
    </div>
  </header>

  <!-- P12：打开场景（已有种子 + 已保存场景）。 -->
  <AwDialog
    v-model="showOpen"
    title="打开场景"
    width="560px"
    confirm-text="关闭"
    :show-cancel="false"
    @confirm="showOpen = false"
  >
    <p v-if="openLoading" class="muted">加载场景列表…</p>
    <p v-else-if="openError" class="save-error">{{ openError }}</p>
    <ul v-else class="scene-list" data-testid="open-scenario-list">
      <li v-for="s in scenarios" :key="s.id">
        <button type="button" class="scene-item" @click="onLoadScenario(s.id)">
          <span class="scene-item-name">{{ s.name }}</span>
          <span class="muted">{{ s.map.mapId }} · v{{ s.version }} · {{ s.engine }}</span>
        </button>
      </li>
      <li v-if="scenarios.length === 0" class="muted">暂无场景</li>
    </ul>
  </AwDialog>

  <!-- P12：版本管理（列表 + 只读快照摘要 + 从版本恢复）。 -->
  <AwDialog
    v-model="showVersions"
    title="版本管理"
    width="640px"
    confirm-text="关闭"
    :show-cancel="false"
    @confirm="showVersions = false"
  >
    <p v-if="!ws.savedScenarioId" class="muted">当前场景尚未保存，没有版本记录。先保存一次。</p>
    <template v-else>
      <p v-if="versionsLoading" class="muted">加载版本列表…</p>
      <p v-else-if="versionsError" class="save-error">{{ versionsError }}</p>
      <ul v-else class="scene-list" data-testid="version-list">
        <li v-for="v in versions" :key="v.id" class="version-item">
          <div>
            <b>{{ v.version }}</b>
            <span class="muted"> · {{ v.createdAt }} · {{ v.createdBy ?? '—' }} · 校验：{{ v.validationStatus }}</span>
            <div class="muted">
              快照：{{ v.snapshot.map.mapId }} · 自车 {{ v.snapshot.egoVehicle.model }} ·
              交通 {{ (v.snapshot.traffic ?? []).length }} · 传感器 {{ (v.snapshot.sensors ?? []).length }}
            </div>
          </div>
          <AwButton size="small" :loading="ws.saving" @click="onRestoreVersion(v.id)">
            恢复为草稿
          </AwButton>
        </li>
        <li v-if="versions.length === 0" class="muted">暂无版本记录</li>
      </ul>
      <p v-if="ws.saveError" class="save-error">{{ ws.saveError }}</p>
    </template>
  </AwDialog>

  <!-- P12：另存为（新 id、新名称、版本 v1；原场景不受影响）。 -->
  <AwDialog
    v-model="showSaveAs"
    title="另存为新场景"
    confirm-text="保存"
    :confirm-loading="ws.saving"
    @confirm="onSaveAsConfirm"
  >
    <AwInput v-model="saveAsName" placeholder="新场景名称" aria-label="新场景名称" />
    <p v-if="ws.saveError" class="save-error">{{ ws.saveError }}</p>
  </AwDialog>

  <!-- P12：校验失败（字段级问题列表；编辑内容已保留）。 -->
  <AwDialog
    v-model="showValidation"
    title="校验失败"
    confirm-text="知道了"
    :show-cancel="false"
    @confirm="showValidation = false"
  >
    <p>以下字段未通过校验，场景未保存，编辑内容已保留：</p>
    <ul class="issue-list">
      <li v-for="issue in ws.validationIssues" :key="issue.field">
        <b>{{ issue.field }}</b>：{{ issue.message }}
      </li>
    </ul>
  </AwDialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { AwButton, AwDialog, AwInput, AwStatusTag, confirmDialog, toast } from '../../../shared/components'
import { api } from '../../../api'
import type { ScenarioSummary } from '../../../api'
import type { ScenarioVersion } from '../../simulation/models/scene'
import { useSimulationStore } from '../../simulation/stores/simulation'
import { useWorkstationStore } from '../stores/workstation'

const sim = useSimulationStore()
const ws = useWorkstationStore()
const router = useRouter()

// P13：Run 状态标签颜色（运行中/就绪=success，失败=error，校验/初始化/停止中=warning，其余=info）。
const runTagStatus = computed(() => {
  switch (sim.runState) {
    case 'RUNNING': case 'READY': return 'success'
    case 'FAILED': return 'danger'
    case 'VALIDATING': case 'INITIALIZING': case 'STOPPING': return 'warning'
    default: return 'info'
  }
})

const showOpen = ref(false)
const showVersions = ref(false)
const showSaveAs = ref(false)
const showValidation = ref(false)
const scenarios = ref<ScenarioSummary[]>([])
const versions = ref<ScenarioVersion[]>([])
const openLoading = ref(false)
const openError = ref('')
const versionsLoading = ref(false)
const versionsError = ref('')
const saveAsName = ref('')
const fileInput = ref<HTMLInputElement | null>(null)

function toggleFullscreen() {
  if (document.fullscreenElement) void document.exitFullscreen()
  else void document.documentElement.requestFullscreen()
}

/** 退出：有未保存内容时弹三选框（保存/放弃/取消），否则直接回管理平台。 */
function onExit() {
  if (ws.dirty) {
    ws.showExitDialog = true
    return
  }
  void router.push('/')
}

function showIssuesIfAny(): void {
  if (ws.validationIssues.length > 0) showValidation.value = true
}

async function onSave() {
  const ok = await ws.saveScene()
  if (ok) toast.show({ message: `场景已保存（${ws.sceneVersion}）`, type: 'success' })
  else {
    showIssuesIfAny()
    toast.show({ message: `保存失败：${ws.saveError}，编辑内容已保留`, type: 'error' })
  }
}

function onOpenSaveAs() {
  saveAsName.value = `${ws.sceneName}（副本）`
  showSaveAs.value = true
}

async function onSaveAsConfirm() {
  const ok = await ws.saveSceneAs(saveAsName.value)
  if (ok) {
    showSaveAs.value = false
    toast.show({ message: `已另存为“${ws.sceneName}”（${ws.sceneVersion}）`, type: 'success' })
  } else {
    showIssuesIfAny()
  }
  // 失败时弹窗保持打开，显示错误，编辑内容保留。
}

async function openOpenDialog() {
  showOpen.value = true
  openLoading.value = true
  openError.value = ''
  try {
    const res = await api.listScenarios()
    scenarios.value = res.scenarios
  } catch (e) {
    openError.value = e instanceof Error ? e.message : String(e)
  } finally {
    openLoading.value = false
  }
}

async function onLoadScenario(id: string) {
  if (ws.dirty) {
    const ok = await confirmDialog({
      title: '打开场景',
      message: '当前有未保存的更改，打开另一场景将丢弃这些更改。继续吗？',
      confirmText: '放弃更改并打开',
      type: 'warning',
    })
    if (!ok) return
  }
  const loaded = await ws.loadScenario(id)
  if (loaded) {
    showOpen.value = false
    toast.show({ message: `已打开场景“${ws.sceneName}”`, type: 'success' })
  } else {
    showIssuesIfAny()
    toast.show({ message: `打开失败：${ws.saveError}，当前编辑内容已保留`, type: 'error' })
  }
}

async function openVersionDialog() {
  showVersions.value = true
  if (!ws.savedScenarioId) return
  versionsLoading.value = true
  versionsError.value = ''
  try {
    const res = await api.listScenarioVersions(ws.savedScenarioId)
    versions.value = res.versions
  } catch (e) {
    versionsError.value = e instanceof Error ? e.message : String(e)
  } finally {
    versionsLoading.value = false
  }
}

async function onRestoreVersion(versionId: string) {
  const ok = await confirmDialog({
    title: '从版本恢复',
    message: '恢复将用该版本快照覆盖当前工作草稿（未保存的更改会丢失），版本本身保持不变。继续吗？',
    confirmText: '恢复为草稿',
    type: 'warning',
  })
  if (!ok) return
  const restored = await ws.restoreVersion(versionId)
  if (restored) {
    showVersions.value = false
    toast.show({ message: '已从版本恢复为工作草稿（未保存）', type: 'success' })
  } else {
    showIssuesIfAny()
    toast.show({ message: `恢复失败：${ws.saveError}，当前编辑内容已保留`, type: 'error' })
  }
}

async function onExport() {
  const ok = await ws.exportCurrentScenario()
  if (ok) toast.show({ message: '场景 JSON 已开始下载', type: 'success' })
  else {
    showIssuesIfAny()
    toast.show({ message: `导出失败：${ws.saveError}`, type: 'error' })
  }
}

function triggerImport() {
  fileInput.value?.click()
}

async function onImportFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (ws.dirty) {
    const ok = await confirmDialog({
      title: '导入场景',
      message: '导入将打开新场景，当前未保存的更改会丢失。继续吗？',
      confirmText: '放弃更改并导入',
      type: 'warning',
    })
    if (!ok) return
  }
  const imported = await ws.importScenarioFile(file)
  if (imported) toast.show({ message: `已导入场景“${ws.sceneName}”`, type: 'success' })
  else {
    showIssuesIfAny()
    toast.show({ message: `导入失败：${ws.saveError}，当前场景未动`, type: 'error' })
  }
}
</script>

<style scoped>
.topbar {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 8px 12px;
  background: var(--aw-color-panel);
  border-bottom: 1px solid var(--aw-color-border);
  flex-wrap: wrap;
  color: var(--aw-color-text-primary);
}
.brand {
  font-weight: 800;
  font-size: 16px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.scenario {
  font-size: var(--aw-font-size-md);
}
.muted {
  color: var(--aw-color-text-secondary);
}
.engine {
  font-size: var(--aw-font-size-sm);
  color: var(--aw-color-text-secondary);
}
/* P13：Run 状态 chip（状态标签 + 绑定版本 + 演示标识）。 */
.run-chip {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--aw-font-size-sm);
  color: var(--aw-color-text-secondary);
}
.clock {
  margin-left: auto;
  font-size: var(--aw-font-size-sm);
  color: var(--aw-color-text-secondary);
  font-variant-numeric: tabular-nums;
}
.fps-low {
  color: var(--aw-color-warning);
  font-weight: 700;
}
.actions {
  display: flex;
  gap: 6px;
  align-items: center;
  flex-wrap: wrap;
}
.save-error {
  font-size: var(--aw-font-size-sm);
  color: var(--aw-color-danger);
}
.scene-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.scene-item {
  display: flex;
  width: 100%;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 10px;
  background: var(--aw-color-panel-secondary);
  border: 1px solid var(--aw-color-border);
  border-radius: 6px;
  color: var(--aw-color-text-primary);
  cursor: pointer;
  text-align: left;
}
.scene-item:hover {
  border-color: var(--aw-color-primary);
}
.scene-item-name {
  font-weight: 700;
}
.version-item {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding: 8px 10px;
  background: var(--aw-color-panel-secondary);
  border: 1px solid var(--aw-color-border);
  border-radius: 6px;
}
.issue-list {
  margin: 8px 0 0;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: var(--aw-font-size-sm);
}
</style>
