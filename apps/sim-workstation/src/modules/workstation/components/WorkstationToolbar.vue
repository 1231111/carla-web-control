<template>
  <div class="toolbar" data-testid="workstation-toolbar">
    <div class="group" role="group" aria-label="文件">
      <AwTooltip content="新建场景（待 P12 场景保存实现）">
        <AwButton size="small" disabled>新建</AwButton>
      </AwTooltip>
      <AwTooltip content="打开场景（待 P12 场景保存实现）">
        <AwButton size="small" disabled>打开</AwButton>
      </AwTooltip>
      <AwTooltip content="保存当前场景到后端">
        <AwButton size="small" variant="primary" :loading="ws.saving" @click="onSave">保存</AwButton>
      </AwTooltip>
      <AwTooltip content="另存为（待 P12 场景保存实现）">
        <AwButton size="small" disabled>另存</AwButton>
      </AwTooltip>
    </div>
    <div class="group" role="group" aria-label="编辑">
      <AwTooltip content="撤销（Ctrl+Z）">
        <AwButton size="small" :disabled="!ws.canUndo" @click="ws.undo()">撤销</AwButton>
      </AwTooltip>
      <AwTooltip content="重做（Ctrl+Shift+Z / Ctrl+Y）">
        <AwButton size="small" :disabled="!ws.canRedo" @click="ws.redo()">重做</AwButton>
      </AwTooltip>
    </div>
    <div class="group" role="group" aria-label="工具">
      <AwTooltip content="选择工具（V）">
        <AwButton size="small" :variant="ws.tool === 'select' ? 'primary' : 'default'" @click="ws.setTool('select')"
          >选择</AwButton
        >
      </AwTooltip>
      <AwTooltip content="移动工具（G）：拖动 Gizmo 移动选中实体，松开提交一条命令">
        <AwButton size="small" :variant="ws.tool === 'move' ? 'primary' : 'default'" @click="ws.setTool('move')"
          >移动</AwButton
        >
      </AwTooltip>
      <AwTooltip content="旋转工具（R）：拖动 Gizmo 旋转选中实体（默认 15° 吸附，按住 Alt 取消）">
        <AwButton size="small" :variant="ws.tool === 'rotate' ? 'primary' : 'default'" @click="ws.setTool('rotate')"
          >旋转</AwButton
        >
      </AwTooltip>
      <AwTooltip content="测量工具（M）：点击地面两点量距，Esc 退出">
        <AwButton size="small" :variant="ws.tool === 'measure' ? 'primary' : 'default'" @click="ws.setTool('measure')"
          >测量</AwButton
        >
      </AwTooltip>
    </div>
    <div class="group" role="group" aria-label="视图">
      <AwTooltip content="切换视角（跟随 / 第三人称 / 俯视 / 自由）">
        <AwButton size="small" @click="cycleCameraMode">视角</AwButton>
      </AwTooltip>
      <AwTooltip :content="sim.showGrid ? '隐藏网格' : '显示网格'">
        <AwButton
          size="small"
          :variant="sim.showGrid ? 'primary' : 'default'"
          @click="sim.setGridVisible(!sim.showGrid)"
          >网格</AwButton
        >
      </AwTooltip>
      <AwTooltip :content="sim.showAxes ? '隐藏坐标轴' : '显示坐标轴'">
        <AwButton
          size="small"
          :variant="sim.showAxes ? 'primary' : 'default'"
          @click="sim.setAxesVisible(!sim.showAxes)"
          >坐标轴</AwButton
        >
      </AwTooltip>
    </div>
    <div class="group" role="group" aria-label="运行">
      <AwTooltip :content="sim.connected ? '断开引擎连接' : '连接引擎'">
        <AwButton size="small" @click="sim.toggleConnect()">{{
          sim.connected ? '断开' : '连接'
        }}</AwButton>
      </AwTooltip>
      <AwTooltip content="运行配置（打开底部运行控制面板）">
        <AwButton size="small" @click="openRunConfig">运行配置</AwButton>
      </AwTooltip>
      <AwTooltip content="校验场景（待 P12 场景保存实现）">
        <AwButton size="small" disabled>校验</AwButton>
      </AwTooltip>
      <AwTooltip :content="runTooltip">
        <AwButton
          size="small"
          variant="primary"
          :disabled="!canRunClick"
          @click="onRunClick"
          >{{ sim.isPaused ? '继续' : sim.runState === 'RUNNING' ? '运行中' : '运行' }}</AwButton
        >
      </AwTooltip>
      <AwTooltip :content="sim.runDisabledReason('pause') || '暂停运行'">
        <AwButton size="small" :disabled="!sim.canPause" @click="onPauseClick">暂停</AwButton>
      </AwTooltip>
      <AwTooltip :content="sim.runDisabledReason('stop') || '停止运行'">
        <AwButton size="small" :disabled="!sim.canStop" @click="onStopClick">停止</AwButton>
      </AwTooltip>
    </div>
    <span v-if="ws.saveError" class="save-error" data-testid="toolbar-save-error"
      >保存失败：{{ ws.saveError }}（编辑内容已保留）</span
    >
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { AwButton, AwTooltip, toast } from '../../../shared/components'
import type { CameraMode } from '../../simulation/views/driverView'
import { useSimulationStore } from '../../simulation/stores/simulation'
import { useWorkstationStore } from '../stores/workstation'

const sim = useSimulationStore()
const ws = useWorkstationStore()

const CAMERA_CYCLE: CameraMode[] = ['follow', 'third', 'top', 'free']
function cycleCameraMode() {
  const i = CAMERA_CYCLE.indexOf(sim.cameraMode)
  sim.setCameraMode(CAMERA_CYCLE[(i + 1) % CAMERA_CYCLE.length])
}

function openRunConfig() {
  ws.bottomCollapsed = false
  ws.bottomTab = 'run'
}

// P13：运行按钮按 Run 状态启用。无记录时走一键启动（创建并启动）；
// READY 启动、PAUSED 恢复；其余状态禁用并说明原因。
const canRunClick = computed(
  () => sim.connected && (!sim.runRecord || sim.canStart || sim.canResume),
)
const runTooltip = computed(() => {
  if (!sim.connected) return '未连接引擎'
  if (!sim.runRecord) return '创建 Run 并开始运行'
  if (sim.isPaused) return '继续运行'
  return sim.runDisabledReason('start') || '开始运行'
})
async function onRunClick() {
  let ok: unknown = null
  if (sim.canResume) ok = await sim.resumeRun()
  else if (sim.canStart) ok = await sim.startRunRecord()
  else if (!sim.runRecord) ok = await sim.startRunRecord()
  else {
    toast.show({ message: sim.runDisabledReason('start'), type: 'warning' })
    return
  }
  if (ok === null && sim.lastError) toast.show({ message: sim.lastError, type: 'error' })
}
async function onPauseClick() {
  if ((await sim.pauseRun()) === null && sim.lastError)
    toast.show({ message: sim.lastError, type: 'error' })
}
async function onStopClick() {
  if ((await sim.stopRun()) === null && sim.lastError)
    toast.show({ message: sim.lastError, type: 'error' })
}

async function onSave() {
  const ok = await ws.saveScene()
  if (ok) toast.show({ message: `场景已保存（${ws.sceneVersion}）`, type: 'success' })
  else toast.show({ message: `保存失败：${ws.saveError}，编辑内容已保留`, type: 'error' })
}
</script>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  gap: 18px;
  padding: 6px 12px;
  background: var(--aw-color-panel);
  border-bottom: 1px solid var(--aw-color-border);
  flex-wrap: wrap;
}
.group {
  display: flex;
  gap: 4px;
  align-items: center;
  padding-right: 18px;
  border-right: 1px solid var(--aw-color-border);
}
.group:last-of-type {
  border-right: none;
}
.save-error {
  font-size: var(--aw-font-size-sm);
  color: var(--aw-color-danger);
}
</style>
