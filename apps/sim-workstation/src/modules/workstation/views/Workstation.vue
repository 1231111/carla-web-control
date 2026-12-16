<template>
  <div class="ws" data-testid="workstation">
    <!-- Disconnected banner -->
    <div v-if="!sim.connected" class="banner" data-testid="disconnected-banner">
      <strong>CARLA 未连接</strong>
      <span>可继续编辑场景草稿。引擎连接与车辆控制在 CARLA 仿真工作站操作。</span>
      <span class="err">{{ sim.lastError }}</span>
      <AwButton variant="primary" size="small" @click="sim.retryConnect()">刷新引擎状态</AwButton>
    </div>

    <!-- WebGL unavailable banner -->
    <div v-if="sim.webglError" class="banner" data-testid="webgl-banner">
      <strong>3D rendering unavailable</strong>
      <span
        >Your browser could not create a WebGL context, so the Driver / LiDAR viewports cannot draw.
        The backend may still be fine — this is a browser/GPU issue, not a backend disconnect.</span
      >
      <span class="err">{{ sim.webglError }}</span>
    </div>

    <div class="ws-header"><WorkstationTopBar /><WorkstationToolbar /></div>

    <!-- 主行：对象树 | 视口区 | 属性面板 -->
    <main class="ws-main">
      <section
        v-if="!ws.treeCollapsed"
        class="ws-side"
        :style="{ flexBasis: ws.treeWidth + '%' }"
        data-testid="ws-tree-pane"
      >
        <div class="ws-side-body"><ObjectTreePanel /></div>
      </section>
      <button v-else class="ws-expand" aria-label="展开对象树" @click="ws.treeCollapsed = false">
        对象树 ▸
      </button>
      <WsDivider
        v-if="!ws.treeCollapsed"
        v-model="ws.treeWidth"
        :min="12"
        :max="30"
        aria-label="拖动调整对象树宽度"
      />

      <section class="ws-center">
        <div class="ws-viewports">
          <section
            class="ws-viewport driver"
            :style="{ flexBasis: ws.lidarCollapsed ? '100%' : ws.driverWidth + '%' }"
            data-testid="ws-driver-pane"
          >
            <div class="vp-head">
              <span>驾驶视图</span>
              <AwStatusTag
                :status="sim.isCarla ? 'info' : 'default'"
                :label="sim.driverBadge"
              />
            </div>
            <div class="vp-body"><DriverViewport /></div>
          </section>
          <WsDivider
            v-if="!ws.lidarCollapsed"
            v-model="ws.driverWidth"
            :min="40"
            :max="80"
            aria-label="拖动调整驾驶视口宽度"
          />
          <section v-if="!ws.lidarCollapsed" class="ws-viewport lidar" data-testid="ws-lidar-pane">
            <div class="vp-head">
              <span>3D LiDAR</span>
              <AwStatusTag
                :status="sim.isCarla ? 'info' : 'default'"
                :label="sim.replayActive ? '历史轨迹' : '场景预览'"
              />
              <button class="vp-collapse" aria-label="折叠 LiDAR 面板" @click="ws.lidarCollapsed = true">
                –
              </button>
            </div>
            <div class="vp-body"><LidarViewport /></div>
          </section>
          <button
            v-else
            class="ws-expand"
            aria-label="展开 LiDAR 面板"
            @click="ws.lidarCollapsed = false"
          >
            LiDAR ▸
          </button>
        </div>
      </section>

      <WsDivider
        v-if="!ws.propsCollapsed"
        v-model="ws.propsWidth"
        :min="18"
        :max="35"
        invert
        aria-label="拖动调整属性面板宽度"
      />
      <section
        v-if="!ws.propsCollapsed"
        class="ws-side"
        :style="{ flexBasis: ws.propsWidth + '%' }"
        data-testid="ws-props-pane"
      >
        <div class="ws-side-body"><PropertiesPanel /></div>
      </section>
      <button v-else class="ws-expand" aria-label="展开属性面板" @click="ws.propsCollapsed = false">
        属性 ▸
      </button>
    </main>

    <BottomPanel />
    <WorkstationStatusBar />

    <!-- 未保存退出确认：保存 / 放弃 / 取消 三选 -->
    <AwDialog
      v-model="ws.showExitDialog"
      title="未保存的更改"
      confirm-text="保存并退出"
      cancel-text="取消"
      :confirm-loading="ws.saving"
      @confirm="onExitSave"
      @cancel="ws.showExitDialog = false"
    >
      <p>当前场景有未保存的更改。保存后退出，或放弃更改直接退出。</p>
      <AwButton variant="danger" text @click="onExitDiscard">放弃更改，直接退出</AwButton>
      <p v-if="ws.saveError" class="save-error">保存失败：{{ ws.saveError }}（编辑内容已保留）</p>
    </AwDialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import { useRouter } from 'vue-router'
import { AwButton, AwDialog, AwStatusTag } from '../../../shared/components'
import { useSimulationStore } from '../../simulation/stores/simulation'
import { useWorkstationStore } from '../stores/workstation'
import DriverViewport from '../../simulation/views/DriverViewport.vue'
import LidarViewport from '../../simulation/views/LidarViewport.vue'
import WorkstationTopBar from '../components/WorkstationTopBar.vue'
import WorkstationToolbar from '../components/WorkstationToolbar.vue'
import ObjectTreePanel from '../components/ObjectTreePanel.vue'
import PropertiesPanel from '../components/PropertiesPanel.vue'
import BottomPanel from '../components/BottomPanel.vue'
import WorkstationStatusBar from '../components/WorkstationStatusBar.vue'
import WsDivider from '../components/WsDivider.vue'
import '../../../app/layout/admin-theme.css'

const sim = useSimulationStore()
const ws = useWorkstationStore()
const router = useRouter()

async function onExitSave() {
  const ok = await ws.saveScene()
  if (ok) {
    ws.showExitDialog = false
    void router.push('/')
  }
  // 保存失败时弹窗保持打开，显示错误，编辑内容保留。
}
function onExitDiscard() {
  ws.showExitDialog = false
  void router.push('/')
}
function onBeforeUnload(e: BeforeUnloadEvent) {
  if (ws.dirty) {
    e.preventDefault()
    e.returnValue = ''
  }
}

/** P04：Esc 取消选取并回到选择工具；P07：Ctrl+Z/Y 撤销/重做，V/G/R/M 切换工具（输入框/下拉框/文本域内不处理）。 */
function onKeyDown(e: KeyboardEvent) {
  const t = e.target as HTMLElement | null
  if (t && (t.tagName === 'INPUT' || t.tagName === 'SELECT' || t.tagName === 'TEXTAREA')) return
  if (e.code === 'Escape') {
    // setTool('select') 会清掉测量点（离开测量工具时）。
    ws.setTool('select')
    ws.selectEntity(null)
    return
  }
  if (e.ctrlKey || e.metaKey) {
    if (e.code === 'KeyZ' && !e.shiftKey) {
      e.preventDefault()
      ws.undo()
    } else if ((e.code === 'KeyZ' && e.shiftKey) || e.code === 'KeyY') {
      e.preventDefault()
      ws.redo()
    }
    return
  }
  if (e.code === 'KeyV') ws.setTool('select')
  else if (e.code === 'KeyG') ws.setTool('move')
  else if (e.code === 'KeyR') ws.setTool('rotate')
  else if (e.code === 'KeyM') ws.setTool('measure')
}

onMounted(() => {
  sim.setSceneEditHandler(() => ws.markDirty())
  // 子组件先挂载（已注册视图实例），再同步当前选择与显隐状态。
  ws.syncViews()
  sim.startRuntime()
  if (router.currentRoute.value.query.panel === 'replay') {
    ws.bottomCollapsed = false
    ws.bottomTab = 'replay'
  }
  window.addEventListener('beforeunload', onBeforeUnload)
  window.addEventListener('keydown', onKeyDown)
})

onUnmounted(() => {
  sim.stopRuntime()
  window.removeEventListener('beforeunload', onBeforeUnload)
  window.removeEventListener('keydown', onKeyDown)
})
</script>

<style scoped>
.ws {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: var(--aw-color-background);
  color: var(--aw-color-text-primary);
  font-family: system-ui, sans-serif;
  overflow: hidden;
}
.banner {
  display: flex;
  gap: 12px;
  align-items: center;
  background: rgb(232 163 61 / 14%);
  color: var(--aw-color-text-primary);
  border-bottom: 1px solid var(--aw-color-warning);
  padding: 8px 14px;
  font-size: 13px;
  flex-wrap: wrap;
}
.banner .err {
  opacity: 0.85;
}
.ws-header {
  display: flex; align-items: stretch; flex-shrink: 0; min-width: 0;
  background: var(--aw-color-panel); border-bottom: 1px solid var(--aw-color-border);
  overflow-x: auto; overflow-y: hidden; scrollbar-width: none;
}
.ws-header::-webkit-scrollbar { display: none; }
.ws-main {
  display: flex;
  flex: 1;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
  gap: 2px;
  background: #05070a;
}
.ws-side {
  flex-shrink: 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
  background: var(--aw-color-panel);
}
.ws-side-body {
  flex: 1;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.ws-center {
  flex: 1;
  min-width: 0;
  display: flex;
}
.ws-viewports {
  display: flex;
  flex: 1;
  min-width: 0;
  gap: 2px;
  background: #05070a;
}
.ws-viewport {
  display: flex;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
  background: var(--aw-color-panel);
}
.ws-viewport.driver {
  flex-shrink: 0;
}
.ws-viewport.lidar {
  flex: 1;
}
.vp-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  background: var(--aw-color-panel-secondary);
  font-size: var(--aw-font-size-sm);
  font-weight: 700;
  border-bottom: 1px solid var(--aw-color-border);
  flex-shrink: 0;
}
.vp-body {
  flex: 1;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
  position: relative;
  display: flex;
  flex-direction: column;
}
.vp-collapse {
  background: none;
  border: 1px solid var(--aw-color-border);
  color: var(--aw-color-text-primary);
  border-radius: 4px;
  cursor: pointer;
  padding: 0 8px;
}
.ws-expand {
  flex: 0 0 24px;
  background: var(--aw-color-panel-secondary);
  color: var(--aw-color-text-primary);
  border: none;
  cursor: pointer;
  font-size: 12px;
}
.save-error {
  color: var(--aw-color-danger);
  font-size: var(--aw-font-size-sm);
}
</style>
