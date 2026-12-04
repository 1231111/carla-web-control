<template>
  <AwPanel title="对象树" aria-label="对象树" class="tree-panel" data-testid="object-tree-panel">
    <template #header-actions>
      <AwButton size="small" text aria-label="折叠对象树面板" @click="ws.treeCollapsed = true">◂</AwButton>
    </template>
    <div ref="panelEl" class="tree-body">
      <div class="tree-search">
        <AwInput
          v-model="query"
          placeholder="搜索对象…"
          size="small"
          aria-label="搜索对象树"
          @change="rebuild"
        />
      </div>
      <!--
        P06：AwTree 未透传 draggable/allow-drag/allow-drop/node-drop/
        node-contextmenu（P01 封装只暴露了 node-click/check-change），
        这里用 Vue 透传属性（fallthrough）把它们递给根组件 ElTree：
        draggable/allow-drag/allow-drop 作为 props，node-drop 与
        node-contextmenu 作为事件监听。不要在 AwTree 外另造一套树。
      -->
      <AwTree
        :key="treeKey"
        :data="filtered"
        :default-expand-all="expandAll"
        aria-label="场景对象树"
        :draggable="true"
        :allow-drag="allowDrag"
        :allow-drop="allowDrop"
        @node-click="onNodeClick"
        @node-drop="onNodeDrop"
        @node-contextmenu="onNodeContextMenu"
      />
      <!-- 多选汇总栏（P06：多选状态与批量操作；属性面板不在 P06 允许修改文件内，见 A52） -->
      <div v-if="ws.selectedNodeIds.size > 1" class="multi-bar" data-testid="multi-select-bar">
        <span class="multi-summary">{{ multiSummary }}</span>
        <div class="multi-actions">
          <AwButton size="small" :disabled="multiNpcIds.length === 0" @click="onBatchVisibility(true)">全部显示</AwButton>
          <AwButton size="small" :disabled="multiNpcIds.length === 0" @click="onBatchVisibility(false)">全部隐藏</AwButton>
          <AwButton size="small" :disabled="multiNpcIds.length === 0" @click="onBatchLock(true)">锁定</AwButton>
          <AwButton size="small" :disabled="multiNpcIds.length === 0" @click="onBatchLock(false)">解锁</AwButton>
          <AwButton size="small" variant="danger" :disabled="multiDeletableIds.length === 0" @click="onDeleteSelection">删除</AwButton>
        </div>
      </div>
      <p class="tree-note">
        单击选中，Ctrl/Shift 多选；右键菜单可重命名/删除/显隐/锁定/定位/排序；拖拽同类对象排序、传感器拖到车辆上换挂；Del 删除、F2 重命名。
        删除与重命名只改工作草稿，保存后生效；运行中的仿真不受影响。
      </p>
    </div>

    <AwContextMenu v-model="menuOpen" :x="menuX" :y="menuY" :items="menuItems" @select="onMenuSelect" />

    <AwDialog
      v-model="renameOpen"
      title="重命名"
      confirm-text="确定"
      cancel-text="取消"
      @confirm="onRenameConfirm"
      @cancel="onRenameCancel"
    >
      <div class="rename-body">
        <AwInput
          v-model="renameValue"
          aria-label="新名称"
          placeholder="输入新名称"
          @change="renameError = ''"
        />
        <p v-if="renameError" class="rename-error">{{ renameError }}</p>
        <p v-else class="rename-hint">同级不能重名；重命名只改工作草稿，保存后生效。</p>
      </div>
    </AwDialog>
  </AwPanel>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  AwButton,
  AwContextMenu,
  AwDialog,
  AwInput,
  AwPanel,
  AwTree,
  toast,
} from '../../../shared/components'
import type { MenuItem, TreeNodeItem } from '../../../shared/components'
import { useSimulationStore } from '../../simulation/stores/simulation'
import { useWorkstationStore } from '../stores/workstation'
import {
  baseLabelOf,
  buildObjectTree,
  canDeleteNode,
  canDrop,
  canRenameNode,
  filterObjectTree,
  findParentNode,
  findTreeNode,
  flattenTreeNodes,
  nextSelectionAfterDelete,
  reorderIds,
  siblingNames,
  validateEntityName,
} from '../models/objectTree'
import type { DropType, ObjectTreeNode } from '../models/objectTree'

const sim = useSimulationStore()
const ws = useWorkstationStore()
const query = ref('')
const treeData = ref<ObjectTreeNode[]>([])
const panelEl = ref<HTMLElement | null>(null)

/** 展开/折叠全部：改 key 强制重挂 AwTree（ElTree 只在挂载时应用 default-expand-all）。 */
const expandAll = ref(true)
const treeKey = ref(0)

/** 给所有选中节点加“（已选）”后缀（AwTree 不暴露当前选中键，用标签标示，P03 做法沿用至多选）。 */
function markSelected(nodes: ObjectTreeNode[], selectedIds: ReadonlySet<string>): ObjectTreeNode[] {
  return nodes.map((n) => {
    const copy: ObjectTreeNode = { ...n }
    if (selectedIds.has(String(n.id))) copy.label = `${n.label}（已选）`
    if (n.children) copy.children = markSelected(n.children as ObjectTreeNode[], selectedIds)
    return copy
  })
}

function rebuild() {
  treeData.value = markSelected(
    buildObjectTree(
      sim.state,
      { hiddenNpcIds: ws.hiddenNpcIds, lockedIds: ws.lockedIds },
      { isCarla: sim.isCarla, routeSet: sim.routeSet },
      ws.treeDraft,
    ),
    ws.selectedNodeIds,
  )
}

// 树每秒重建一次（速度标签 1 Hz 更新）；状态 10 Hz 推送不直接驱动重建，
// 避免 ElTree 在每次数据替换时重置展开状态。
let timer: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  rebuild()
  timer = setInterval(rebuild, 1000)
  window.addEventListener('keydown', onWindowKeyDown)
  window.addEventListener('keyup', onWindowKeyUp)
  window.addEventListener('blur', resetModifiers)
})
onUnmounted(() => {
  if (timer) clearInterval(timer)
  window.removeEventListener('keydown', onWindowKeyDown)
  window.removeEventListener('keyup', onWindowKeyUp)
  window.removeEventListener('blur', resetModifiers)
})
// 选择/显隐/锁定/草稿变化立即重建（标签后缀与草稿覆盖实时更新）。
watch(
  [
    () => ws.selectedNodeId,
    () => ws.selectedNodeIds,
    () => ws.hiddenNpcIds,
    () => ws.lockedIds,
    () => ws.draftNames,
    () => ws.draftDeletedIds,
    () => ws.draftOrder,
    () => ws.draftSensorMounts,
  ],
  rebuild,
)

const filtered = computed(() => filterObjectTree(treeData.value, query.value))
/** 当前可见节点（深度优先，Shift 范围选择用）。 */
const flatIds = computed(() => flattenTreeNodes(filtered.value).map((n) => String(n.id)))

// ---- 修饰键跟踪（AwTree 的 node-click 只传节点数据，不带 MouseEvent） ----
const modifiers = ref({ ctrl: false, shift: false })
function syncModifiers(e: KeyboardEvent) {
  modifiers.value = { ctrl: e.ctrlKey || e.metaKey, shift: e.shiftKey }
}
function resetModifiers() {
  modifiers.value = { ctrl: false, shift: false }
}
function onWindowKeyUp(e: KeyboardEvent) {
  syncModifiers(e)
}
function onWindowKeyDown(e: KeyboardEvent) {
  syncModifiers(e)
  const t = e.target as HTMLElement | null
  if (t && (t.tagName === 'INPUT' || t.tagName === 'SELECT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  // 只在树面板内（或 body 获得焦点时）处理 F2/Del，避免在别的面板按键时误删。
  const inScope =
    !t ||
    t === document.body ||
    t === document.documentElement ||
    (t instanceof Node && (panelEl.value?.contains(t) ?? false))
  if (!inScope) return
  if (e.key === 'F2') {
    e.preventDefault()
    openRename()
  } else if (e.key === 'Delete') {
    e.preventDefault()
    void onDeleteSelection()
  }
}

function onNodeClick(node: TreeNodeItem) {
  ws.toggleNodeSelection(String(node.id), modifiers.value, flatIds.value)
}

// ---- 拖拽（ElTree 节点对象：.data 为 ObjectTreeNode） ----
interface ElTreeNode {
  data: ObjectTreeNode
}
function allowDrag(node: ElTreeNode): boolean {
  const data = node.data
  if (!data?.draggable) return false
  if (data.entityId && ws.lockedIds.has(data.entityId)) return false
  return true
}
function allowDrop(draggingNode: ElTreeNode, dropNode: ElTreeNode, type: DropType): boolean {
  return canDrop(draggingNode.data, dropNode.data, type, ws.lockedIds).ok
}
function onNodeDrop(draggingNode: ElTreeNode, dropNode: ElTreeNode, dropType: DropType) {
  const drag = draggingNode.data
  const target = dropNode.data
  const check = canDrop(drag, target, dropType, ws.lockedIds)
  if (!check.ok) {
    toast.show({ message: `无法拖拽：${check.reason ?? '不允许的操作'}`, type: 'warning' })
    return
  }
  // 传感器换挂：inner 落到自车/NPC 上。
  if (drag.kind === 'sensor' && dropType === 'inner') {
    const mountEntityId = target.kind === 'ego' ? 'ego' : (target.entityId ?? '')
    if (!mountEntityId) return
    ws.remountSensor(String(drag.id), mountEntityId)
    toast.show({ message: `${baseLabelOf(drag)} 已挂载到 ${baseLabelOf(target)}（草稿）`, type: 'success' })
    rebuild()
    return
  }
  // 同级排序：父节点 = before/after 时落点的父节点，inner 时落点本身（分类）。
  const parentId = dropType === 'inner' ? String(target.id) : (target.parentId ?? '')
  if (!parentId) return
  const parent = findTreeNode(treeData.value, parentId)
  const siblingIds = ((parent?.children as ObjectTreeNode[] | undefined) ?? [])
    .filter((n) => !n.disabled)
    .map((n) => String(n.id))
  const newOrder = reorderIds(siblingIds, String(drag.id), dropType === 'inner' ? null : String(target.id), dropType)
  ws.reorderSiblings(parentId, newOrder)
  toast.show({ message: `${baseLabelOf(drag)} 已移动（草稿）`, type: 'success' })
  rebuild()
}

// ---- 右键菜单 ----
const menuOpen = ref(false)
const menuX = ref(0)
const menuY = ref(0)
const menuNode = ref<ObjectTreeNode | null>(null)

const menuItems = computed<MenuItem[]>(() => {
  const node = menuNode.value
  if (!node) return []
  const isNpc = node.kind === 'npc' && !!node.entityId
  const isLocked = !!node.entityId && ws.lockedIds.has(node.entityId)
  const isHidden = !!node.entityId && ws.hiddenNpcIds.has(node.entityId)
  const rename = canRenameNode(node, ws.lockedIds)
  const del = canDeleteNode(node, ws.lockedIds)
  const parent = findParentNode(treeData.value, String(node.id))
  const siblings = ((parent?.children as ObjectTreeNode[] | undefined) ?? []).filter((n) => !n.disabled)
  const idx = siblings.findIndex((n) => String(n.id) === String(node.id))
  return [
    { key: 'locate', label: '定位', disabled: node.kind !== 'ego' && !isNpc },
    { key: 'toggle-visibility', label: isHidden ? '显示' : '隐藏', disabled: !isNpc || isLocked },
    { key: 'toggle-lock', label: isLocked ? '解锁' : '锁定', disabled: !isNpc },
    { key: 'rename', label: '重命名…', disabled: !rename.ok },
    { key: 'delete', label: '删除…', disabled: !del.ok, danger: true },
    { key: 'move-up', label: '上移', disabled: !node.draggable || idx <= 0 },
    { key: 'move-down', label: '下移', disabled: !node.draggable || idx < 0 || idx >= siblings.length - 1 },
    { key: 'expand-all', label: '展开全部' },
    { key: 'collapse-all', label: '折叠全部' },
  ]
})

function onNodeContextMenu(event: MouseEvent, data: TreeNodeItem) {
  event.preventDefault()
  const node = data as ObjectTreeNode
  // 右键已在多选集合内的节点时保留集合，否则单选该节点。
  if (!ws.selectedNodeIds.has(String(node.id))) {
    ws.selectNode(node)
  }
  menuNode.value = node
  menuX.value = event.clientX
  menuY.value = event.clientY
  menuOpen.value = true
}

function onMenuSelect(key: string) {
  const node = menuNode.value
  if (!node) return
  if (key === 'expand-all') {
    expandAll.value = true
    treeKey.value += 1
    return
  }
  if (key === 'collapse-all') {
    expandAll.value = false
    treeKey.value += 1
    return
  }
  if (key === 'locate') {
    ws.selectNode(node)
    if (!ws.locateSelected()) toast.show({ message: '找不到该实体的位置', type: 'warning' })
    return
  }
  if (key === 'toggle-visibility' && node.kind === 'npc' && node.entityId) {
    const ok = ws.toggleNpcVisibility(node.entityId)
    if (!ok) toast.show({ message: '该车辆已锁定，不可隐藏', type: 'warning' })
    return
  }
  if (key === 'toggle-lock' && node.entityId) {
    ws.toggleLock(node.entityId)
    return
  }
  if (key === 'rename') {
    openRename(node)
    return
  }
  if (key === 'delete') {
    void onDeleteSelection()
    return
  }
  if (key === 'move-up' || key === 'move-down') {
    moveNodeBy(node, key === 'move-up' ? -1 : 1)
  }
}

function moveNodeBy(node: ObjectTreeNode, direction: -1 | 1) {
  const parent = findParentNode(treeData.value, String(node.id))
  if (!parent) return
  const siblingIds = ((parent.children as ObjectTreeNode[] | undefined) ?? [])
    .filter((n) => !n.disabled)
    .map((n) => String(n.id))
  const idx = siblingIds.indexOf(String(node.id))
  const neighbor = siblingIds[idx + direction]
  if (idx < 0 || !neighbor) return
  const newOrder = reorderIds(siblingIds, String(node.id), neighbor, direction === -1 ? 'before' : 'after')
  ws.reorderSiblings(String(parent.id), newOrder)
  rebuild()
}

// ---- 重命名（AwTree 无节点内容插槽，内联编辑不可行，见 A52；用弹窗代替） ----
const renameOpen = ref(false)
const renameValue = ref('')
const renameError = ref('')
const renameTarget = ref<ObjectTreeNode | null>(null)

function openRename(node?: ObjectTreeNode) {
  const target = node ?? findTreeNode(treeData.value, ws.selectedNodeId ?? '')
  if (!target) {
    toast.show({ message: '请先选中一个对象', type: 'warning' })
    return
  }
  const check = canRenameNode(target, ws.lockedIds)
  if (!check.ok) {
    toast.show({ message: check.reason ?? '该节点不可重命名', type: 'warning' })
    return
  }
  renameTarget.value = target
  renameValue.value = baseLabelOf(target)
  renameError.value = ''
  renameOpen.value = true
}
function onRenameConfirm() {
  const target = renameTarget.value
  if (!target) {
    renameOpen.value = false
    return
  }
  const err = validateEntityName(renameValue.value, siblingNames(treeData.value, String(target.id)))
  if (err) {
    renameError.value = err
    return
  }
  if (ws.applyRename(String(target.id), renameValue.value)) {
    toast.show({ message: `已重命名为“${renameValue.value.trim()}”（草稿）`, type: 'success' })
    renameOpen.value = false
    rebuild()
  } else {
    renameError.value = '重命名失败，请重试'
  }
}
function onRenameCancel() {
  renameOpen.value = false
  renameError.value = ''
}

// ---- 删除 ----
function selectedTargets(): ObjectTreeNode[] {
  const out: ObjectTreeNode[] = []
  for (const id of ws.selectedNodeIds) {
    const node = findTreeNode(treeData.value, id)
    if (node) out.push(node)
  }
  if (out.length === 0 && ws.selectedNodeId) {
    const node = findTreeNode(treeData.value, ws.selectedNodeId)
    if (node) out.push(node)
  }
  return out
}

async function onDeleteSelection() {
  const targets = selectedTargets()
  if (targets.length === 0) {
    toast.show({ message: '请先选中要删除的对象', type: 'warning' })
    return
  }
  const deletable = targets.filter((t) => canDeleteNode(t, ws.lockedIds).ok)
  if (deletable.length === 0) {
    toast.show({ message: '所选对象不可删除（自车/地图/分类/交通灯/运行日志不可删除）', type: 'warning' })
    return
  }
  const deletedAfter = new Set([...ws.draftDeletedIds, ...deletable.map((t) => String(t.id))])
  const nextId = nextSelectionAfterDelete(treeData.value, deletedAfter, ws.selectedNodeId)
  const ok = await ws.deleteNodes(deletable, nextId)
  if (ok) {
    const excluded = targets.length - deletable.length
    toast.show({
      message:
        `已删除 ${deletable.length} 个对象（草稿，保存后生效）` +
        (excluded > 0 ? `；已排除 ${excluded} 个不可删除的对象` : ''),
      type: 'success',
    })
    rebuild()
  }
}

// ---- 多选批量操作（只对 NPC 生效显隐/锁定；删除走统一删除流程） ----
const multiNodes = computed<ObjectTreeNode[]>(() => {
  const out: ObjectTreeNode[] = []
  for (const id of ws.selectedNodeIds) {
    const node = findTreeNode(treeData.value, id)
    if (node) out.push(node)
  }
  return out
})
const multiNpcIds = computed(() =>
  multiNodes.value.filter((n) => n.kind === 'npc' && n.entityId).map((n) => n.entityId as string),
)
const multiDeletableIds = computed(() =>
  multiNodes.value.filter((n) => canDeleteNode(n, ws.lockedIds).ok).map((n) => String(n.id)),
)
const multiSummary = computed(() => {
  const counts = new Map<string, number>()
  for (const n of multiNodes.value) {
    const label =
      n.kind === 'npc'
        ? '交通车辆'
        : n.kind === 'sensor'
          ? '传感器'
          : n.kind === 'ego'
            ? '自车'
            : n.kind === 'route'
              ? '路线'
              : n.kind === 'event'
                ? '事件'
                : '对象'
    counts.set(label, (counts.get(label) ?? 0) + 1)
  }
  const parts = [...counts.entries()].map(([k, v]) => `${v} 个${k}`)
  return `已选 ${multiNodes.value.length} 个对象（${parts.join('、')}）`
})

function onBatchVisibility(visible: boolean) {
  const { applied, skippedLocked } = ws.batchSetNpcVisibility(multiNpcIds.value, visible)
  toast.show({
    message:
      `已${visible ? '显示' : '隐藏'} ${applied.length} 辆车` +
      (skippedLocked.length > 0 ? `；${skippedLocked.length} 辆已锁定，已跳过` : ''),
    type: 'success',
  })
  rebuild()
}
function onBatchLock(locked: boolean) {
  ws.batchSetLock(multiNpcIds.value, locked)
  toast.show({ message: `已${locked ? '锁定' : '解锁'} ${multiNpcIds.value.length} 辆车`, type: 'success' })
  rebuild()
}
</script>

<style scoped>
.tree-panel {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.tree-panel :deep(.aw-panel-body) {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
}
.tree-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow-y: auto;
}
.tree-search {
  padding: 8px 12px 4px;
}
.multi-bar {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 12px;
  border-top: 1px solid var(--aw-color-border);
  background: var(--aw-color-panel-secondary);
}
.multi-summary {
  font-size: 12px;
  font-weight: 600;
  color: var(--aw-color-text-primary);
}
.multi-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.tree-note {
  margin: 0;
  padding: 8px 12px;
  font-size: 11px;
  color: var(--aw-color-text-secondary);
  border-top: 1px solid var(--aw-color-border);
}
.rename-body {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.rename-error {
  margin: 0;
  font-size: 12px;
  color: var(--aw-color-danger);
}
.rename-hint {
  margin: 0;
  font-size: 12px;
  color: var(--aw-color-text-secondary);
}
</style>
