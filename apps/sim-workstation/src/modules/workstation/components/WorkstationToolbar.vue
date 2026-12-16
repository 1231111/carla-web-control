<template>
  <div class="toolbar" data-testid="workstation-toolbar">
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
      <AwButton size="small" @click="openRunConfig">运行状态</AwButton>
      <RouterLink class="workstation-link" to="/simulation">实时仿真视口</RouterLink>
      <AwTooltip content="校验场景（待 P12 场景保存实现）">
        <AwButton size="small" disabled>校验</AwButton>
      </AwTooltip>
    </div>
    <span v-if="ws.saveError" class="save-error" data-testid="toolbar-save-error"
      >保存失败：{{ ws.saveError }}（编辑内容已保留）</span
    >
  </div>
</template>

<script setup lang="ts">
import { AwButton, AwTooltip } from '../../../shared/components'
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

</script>

<style scoped>
.workstation-link { color: var(--aw-color-info); padding: 4px 8px; text-decoration: none; font-size: var(--aw-font-size-sm); }
.toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 10px;
  flex-shrink: 0;
  flex-wrap: nowrap;
  white-space: nowrap;
}
.group {
  display: flex;
  gap: 4px;
  align-items: center;
  padding-right: 10px;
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
