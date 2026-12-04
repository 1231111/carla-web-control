/**
 * src/modules/workstation/models/objectTree.ts — P03 对象树模型 + P06 补齐。
 * 按总规格 §5 的对象树分类，从实时 RunState 生成节点。
 * 纯函数：不依赖 store，便于测试。
 *
 * P06：节点扩展 parentId / order / draggable / allowedDropTargets；
 * 草稿叠加（ObjectTreeDraft）——重命名、删除、排序、传感器换挂都只改
 * 前端工作草稿（覆盖层），不碰实时运行状态与后端；保存落盘是 P12。
 * 树每秒从 RunState 重建，草稿覆盖层每次重建都重新应用，所以编辑
 * 结果在重建后仍然保持（删除的节点不会复活、顺序不会复位）。
 */
import type { RunState } from '../../../api'
import type { TreeNodeItem } from '../../../shared/components'

export type ObjectTreeNodeKind =
  | 'map'
  | 'traffic-light'
  | 'ego'
  | 'npc'
  | 'pedestrian'
  | 'bicycle'
  | 'sensor'
  | 'obstacle'
  | 'route'
  | 'event'
  | 'category'

/** 拖拽落点类型：before/after = 同级排序，inner = 拖入目标内部（换父/挂载）。 */
export type DropType = 'before' | 'after' | 'inner'

export interface ObjectTreeNode extends TreeNodeItem {
  kind: ObjectTreeNodeKind
  /** 实体 id：'ego' | NPC id | 传感器键 | 事件 id；分类节点无。 */
  entityId?: string
  visible?: boolean
  locked?: boolean
  /** P06：父节点 id（顶层节点无）。 */
  parentId?: string
  /** P06：同级内顺序（由生成顺序或草稿排序决定）。 */
  order?: number
  /** P06：该节点是否可被拖动。 */
  draggable?: boolean
  /** P06：作为落点时允许的拖拽类型（见 A51 拖拽规则）。 */
  allowedDropTargets?: DropType[]
}

export interface ObjectTreeUiState {
  hiddenNpcIds: ReadonlySet<string>
  lockedIds: ReadonlySet<string>
}

/**
 * P06 工作草稿覆盖层（全部按树节点 id 索引；值均为节点 id 或实体 id）。
 * - names：节点 id → 显示名（重命名；见 A50——实体模型无 name 字段，
 *   名字只存在于前端草稿覆盖层，P12 保存时再定持久化方式）。
 * - deletedIds：已删除的节点 id（草稿操作，运行中的仿真不受影响）。
 * - order：父节点 id → 排好序的子节点 id 列表（拖拽排序/换父）。
 * - sensorMounts：传感器节点 id → 挂载目标实体 id（'ego' | NPC id）。
 */
export interface ObjectTreeDraft {
  names?: ReadonlyMap<string, string>
  deletedIds?: ReadonlySet<string>
  order?: ReadonlyMap<string, string[]>
  sensorMounts?: ReadonlyMap<string, string>
}

export const EMPTY_DRAFT: ObjectTreeDraft = {}

function suffix(hidden: boolean, locked: boolean): string {
  return `${hidden ? '（已隐藏）' : ''}${locked ? '（已锁定）' : ''}`
}

/** 按草稿顺序重排子节点：列表内的按列表顺序，未列出的按原顺序追加。 */
function applyOrder(children: ObjectTreeNode[], order: readonly string[] | undefined): ObjectTreeNode[] {
  if (!order || order.length === 0) return children
  const rank = new Map(order.map((id, i) => [id, i]))
  return [...children].sort((a, b) => {
    const ra = rank.get(String(a.id))
    const rb = rank.get(String(b.id))
    if (ra === undefined && rb === undefined) return (a.order ?? 0) - (b.order ?? 0)
    if (ra === undefined) return 1
    if (rb === undefined) return -1
    return ra - rb
  })
}

/** 删除后若整组被删空，留一个说明占位（不造假实体，只说明草稿状态）。 */
function deletedPlaceholder(parentId: string, kind: ObjectTreeNodeKind, count: number): ObjectTreeNode {
  return {
    id: `${parentId}-deleted`,
    kind,
    label: `已删除 ${count} 个（草稿，未保存）`,
    disabled: true,
    parentId,
  }
}

export function buildObjectTree(
  state: RunState | null,
  ui: ObjectTreeUiState,
  opts: { isCarla: boolean; routeSet: boolean },
  draft: ObjectTreeDraft = EMPTY_DRAFT,
): ObjectTreeNode[] {
  const names = draft.names ?? new Map<string, string>()
  const deletedIds = draft.deletedIds ?? new Set<string>()
  const order = draft.order ?? new Map<string, string[]>()
  const sensorMounts = draft.sensorMounts ?? new Map<string, string>()
  const isDeleted = (id: string) => deletedIds.has(id)
  /** 显示名：草稿重命名优先，否则用默认标签。 */
  const displayName = (id: string, fallback: string) => names.get(id) ?? fallback

  const phase = state?.trafficLight?.phase ?? '—'
  const phaseLabel =
    phase === '—' ? '未连接' : phase.toLowerCase().includes('red') ? '红灯' : phase.toLowerCase().includes('yellow') || phase.toLowerCase().includes('amber') ? '黄灯' : '绿灯'

  const mapNode: ObjectTreeNode = {
    id: 'map',
    kind: 'map',
    label: state ? 'Town03 · 城市路口' : 'Town03 · 城市路口（未连接）',
    children: state
      ? [0, 1, 2, 3]
          .map((i) => ({
            id: `tl-${i}`,
            kind: 'traffic-light' as const,
            label: `交通灯 ${i + 1} · ${phaseLabel}（${phase}）`,
            parentId: 'map',
            order: i,
            draggable: false,
            allowedDropTargets: [] as DropType[],
          }))
          .filter((n) => !isDeleted(n.id))
      : [],
  }

  const egoSpeed = state ? `${(state.ego.speed * 3.6).toFixed(0)} km/h` : '—'
  const egoNode: ObjectTreeNode = {
    id: 'ego',
    kind: 'ego',
    entityId: 'ego',
    label: `${displayName('ego', `Ego · ${opts.isCarla ? 'Tesla Model 3' : 'Ferrari 488'}`)} · ${egoSpeed}`,
    draggable: false,
    // 自车是传感器换挂的目标（inner），不是拖拽源。
    allowedDropTargets: ['inner'],
  }

  const npcDeletedCount = state ? state.npcs.filter((n) => isDeleted(`npc-${n.id}`)).length : 0
  const npcChildren: ObjectTreeNode[] =
    state && state.npcs.length > 0
      ? applyOrder(
          state.npcs
            .filter((npc) => !isDeleted(`npc-${npc.id}`))
            .map((npc, i) => ({
              id: `npc-${npc.id}`,
              kind: 'npc' as const,
              entityId: npc.id,
              label: `${displayName(`npc-${npc.id}`, `${npc.type} ${npc.id}`)} · ${(npc.speed * 3.6).toFixed(0)} km/h${suffix(
                ui.hiddenNpcIds.has(npc.id),
                ui.lockedIds.has(npc.id),
              )}`,
              visible: !ui.hiddenNpcIds.has(npc.id),
              locked: ui.lockedIds.has(npc.id),
              parentId: 'cat-npc',
              order: i,
              draggable: true,
              // NPC 可同级排序（before/after），也可接受传感器换挂（inner）。
              allowedDropTargets: ['before', 'after', 'inner'],
            })),
          order.get('cat-npc'),
        )
      : []
  if (npcChildren.length === 0) {
    npcChildren.push(
      npcDeletedCount > 0
        ? deletedPlaceholder('cat-npc', 'npc', npcDeletedCount)
        : {
            id: 'npc-empty',
            kind: 'npc',
            label: '暂无交通车辆',
            disabled: true,
            parentId: 'cat-npc',
          },
    )
  }
  const npcNode: ObjectTreeNode = {
    id: 'cat-npc',
    kind: 'category',
    label: `交通车辆（${state?.npcs.length ?? 0}）`,
    children: npcChildren,
    // 拖 NPC 到分类上 = 追加到末尾（inner）。
    allowedDropTargets: ['inner'],
  }

  const sensorChildren: ObjectTreeNode[] = applyOrder(
    (['camera', 'lidar', 'radar'] as const)
      .filter((key) => !isDeleted(`sensor-${key}`))
      .map((key, i) => {
        const base =
          key === 'camera'
            ? `Camera · ${state?.sensors.camera ?? '—'}`
            : key === 'lidar'
              ? `LiDAR · ${state?.sensors.lidar ?? '—'}${opts.isCarla ? '（真实点云）' : '（Demo 模拟）'}`
              : `Radar · ${state?.sensors.radar ?? '—'}`
        const mount = sensorMounts.get(`sensor-${key}`)
        const mountSuffix =
          mount && mount !== 'ego' ? `（已挂载到 ${displayName(`npc-${mount}`, mount)}）` : ''
        return {
          id: `sensor-${key}`,
          kind: 'sensor' as const,
          entityId: key,
          label: `${displayName(`sensor-${key}`, base)}${mountSuffix}`,
          parentId: 'cat-sensor',
          order: i,
          draggable: true,
          // 传感器不可作为落点（换挂目标是车辆，不是传感器）。
          allowedDropTargets: [] as DropType[],
        }
      }),
    order.get('cat-sensor'),
  )
  if (sensorChildren.length === 0) {
    sensorChildren.push(deletedPlaceholder('cat-sensor', 'sensor', 3))
  }
  const sensorNode: ObjectTreeNode = {
    id: 'cat-sensor',
    kind: 'category',
    label: '传感器',
    children: sensorChildren,
    allowedDropTargets: [] as DropType[],
  }

  const eventDeletedCount =
    state && state.events.length > 0
      ? state.events.filter((e) => isDeleted(`event-${e.id}`)).length
      : 0
  const eventChildren: ObjectTreeNode[] =
    state && state.events.length > 0
      ? applyOrder(
          state.events
            .slice(-20)
            .reverse()
            .filter((e) => !isDeleted(`event-${e.id}`))
            .map((e, i) => ({
              id: `event-${e.id}`,
              kind: 'event' as const,
              entityId: String(e.id),
              label: `${e.time.toFixed(1)}s · ${e.type} — ${e.message}`,
              parentId: 'cat-event',
              order: i,
              draggable: false,
              allowedDropTargets: [] as DropType[],
            })),
          order.get('cat-event'),
        )
      : []
  if (eventChildren.length === 0) {
    eventChildren.push(
      eventDeletedCount > 0
        ? deletedPlaceholder('cat-event', 'event', eventDeletedCount)
        : { id: 'event-empty', kind: 'event', label: '暂无事件', disabled: true, parentId: 'cat-event' },
    )
  }

  // 空分类的占位子节点：显式标注 ObjectTreeNode[]，否则内联字面量会按
  // TreeNodeItem[]（无 kind 字段）做多余属性检查而报 TS2353。
  // P09：行人/自行车子节点取自实时 RunState.participants（Demo 引擎回推）。
  const participantStatus = (p: { active: boolean; finished: boolean }): string =>
    p.finished ? '已完成' : p.active ? '运动中' : '等待触发'
  const participantChildren = (
    kind: 'pedestrian' | 'bicycle',
    parentId: string,
  ): ObjectTreeNode[] => {
    // 树 kind 是 'bicycle'，后端/快照 kind 是 'cyclist'——此处按后端 kind 过滤。
    const stateKind = kind === 'bicycle' ? 'cyclist' : 'pedestrian'
    const parts = (state?.participants ?? []).filter((p) => p.kind === stateKind)
    if (parts.length === 0) return []
    return applyOrder(
      parts
        .filter((p) => !isDeleted(`${kind === 'pedestrian' ? 'ped' : 'bike'}-${p.id}`))
        .map((p, i) => {
          const nodeId = `${kind === 'pedestrian' ? 'ped' : 'bike'}-${p.id}`
          return {
            id: nodeId,
            kind,
            entityId: p.id,
            label: `${displayName(nodeId, `${kind === 'pedestrian' ? '行人' : '自行车'} ${p.model} ${p.id}`)} · ${(p.speed * 3.6).toFixed(1)} km/h · ${participantStatus(p)}${suffix(
              ui.hiddenNpcIds.has(p.id),
              ui.lockedIds.has(p.id),
            )}`,
            visible: !ui.hiddenNpcIds.has(p.id),
            locked: ui.lockedIds.has(p.id),
            parentId,
            order: i,
            draggable: true,
            // 同级排序（before/after）；行人/自行车不接受传感器换挂。
            allowedDropTargets: ['before', 'after'] as DropType[],
          }
        }),
      order.get(parentId),
    )
  }
  const pedestrianChildren = participantChildren('pedestrian', 'cat-pedestrian')
  if (pedestrianChildren.length === 0) {
    const deletedCount = (state?.participants ?? []).filter(
      (p) => p.kind === 'pedestrian' && isDeleted(`ped-${p.id}`),
    ).length
    pedestrianChildren.push(
      deletedCount > 0
        ? deletedPlaceholder('cat-pedestrian', 'pedestrian', deletedCount)
        : { id: 'ped-empty', kind: 'pedestrian', label: '暂无 — Demo 未生成行人', disabled: true, parentId: 'cat-pedestrian' },
    )
  }
  const bicycleChildren = participantChildren('bicycle', 'cat-bicycle')
  if (bicycleChildren.length === 0) {
    const deletedCount = (state?.participants ?? []).filter(
      (p) => p.kind === 'cyclist' && isDeleted(`bike-${p.id}`),
    ).length
    bicycleChildren.push(
      deletedCount > 0
        ? deletedPlaceholder('cat-bicycle', 'bicycle', deletedCount)
        : { id: 'bike-empty', kind: 'bicycle', label: '暂无 — Demo 未生成非机动车', disabled: true, parentId: 'cat-bicycle' },
    )
  }
  const pedestrianCount = (state?.participants ?? []).filter((p) => p.kind === 'pedestrian').length
  const bicycleCount = (state?.participants ?? []).filter((p) => p.kind === 'cyclist').length
  const obstacleEmpty: ObjectTreeNode[] = [
    { id: 'obs-empty', kind: 'obstacle', label: '暂无障碍物', disabled: true, parentId: 'cat-obstacle' },
  ]
  const routeChildren: ObjectTreeNode[] = isDeleted('route-demo')
    ? [deletedPlaceholder('cat-route', 'route', 1)]
    : [
        {
          id: 'route-demo',
          kind: 'route',
          label: displayName('route-demo', opts.routeSet ? 'Demo 环线 · 已设置' : 'Demo 环线 · 未设置'),
          parentId: 'cat-route',
          order: 0,
          draggable: true,
          allowedDropTargets: ['before', 'after'],
        },
      ]

  return [
    mapNode,
    egoNode,
    npcNode,
    {
      id: 'cat-pedestrian',
      kind: 'category',
      label: `行人（${pedestrianCount}）`,
      children: pedestrianChildren,
      allowedDropTargets: [] as DropType[],
    },
    {
      id: 'cat-bicycle',
      kind: 'category',
      label: `非机动车（${bicycleCount}）`,
      children: bicycleChildren,
      allowedDropTargets: [] as DropType[],
    },
    sensorNode,
    {
      id: 'cat-obstacle',
      kind: 'category',
      label: '障碍物（0）',
      children: obstacleEmpty,
      allowedDropTargets: [] as DropType[],
    },
    {
      id: 'cat-route',
      kind: 'category',
      label: '路线',
      children: routeChildren,
      allowedDropTargets: [] as DropType[],
    },
    { id: 'cat-event', kind: 'category', label: `触发器/事件（${state?.events.length ?? 0}）`, children: eventChildren, allowedDropTargets: [] as DropType[] },
  ]
}

/** 按 label 子串过滤；分类节点只要有子节点命中就保留。 */
export function filterObjectTree(nodes: ObjectTreeNode[], query: string): ObjectTreeNode[] {
  const q = query.trim().toLowerCase()
  if (!q) return nodes
  const out: ObjectTreeNode[] = []
  for (const node of nodes) {
    if (node.label.toLowerCase().includes(q)) {
      out.push(node)
      continue
    }
    const children = (node.children as ObjectTreeNode[] | undefined)?.filter((c) =>
      c.label.toLowerCase().includes(q),
    )
    if (children && children.length > 0) out.push({ ...node, children })
  }
  return out
}

/** 从树节点 id 解析选中实体（'ego' | NPC id | null；分类/传感器/事件不对应三维实体）。 */
export function entityIdOfNode(node: ObjectTreeNode | null | undefined): string | null {
  if (!node) return null
  if (node.kind === 'ego') return 'ego'
  if (node.kind === 'npc') return node.entityId ?? null
  // P09：行人/自行车节点同样对应三维实体（参与者 id）。
  if (node.kind === 'pedestrian' || node.kind === 'bicycle') return node.entityId ?? null
  return null
}

/** 树节点 → 快照实体 id（P05 SceneSnapshot 空间；无对应物时返回 null）。 */
export function snapshotEntityIdOfNode(node: ObjectTreeNode | null | undefined): string | null {
  if (!node) return null
  if (node.kind === 'ego') return 'ego'
  if (node.kind === 'npc') return node.entityId ?? null
  // P09：行人/自行车节点对应快照 traffic 中的参与者实体。
  if (node.kind === 'pedestrian' || node.kind === 'bicycle') return node.entityId ?? null
  // 树上传感器键 camera/lidar/radar → 快照默认套件 id sensor-<key>-ego。
  if (node.kind === 'sensor') return node.entityId ? `sensor-${node.entityId}-ego` : null
  if (node.kind === 'route') return node.id === 'route-demo' ? 'route-demo' : null
  return null
}

/** 可重命名的节点：场景实体（自车/交通参与者/传感器/障碍物/路线）；地图、分类、交通灯、事件（运行日志）不可重命名。 */
export function canRenameNode(node: ObjectTreeNode | null | undefined, lockedIds: ReadonlySet<string>): { ok: boolean; reason?: string } {
  if (!node) return { ok: false, reason: '未选中对象' }
  if (node.disabled) return { ok: false, reason: '该节点不可重命名' }
  if (node.kind === 'map' || node.kind === 'category' || node.kind === 'traffic-light' || node.kind === 'event') {
    return { ok: false, reason: '该节点不可重命名' }
  }
  if (node.entityId && lockedIds.has(node.entityId)) return { ok: false, reason: '该对象已锁定，不可重命名' }
  return { ok: true }
}

/** 可删除的节点：场景实体（交通参与者/传感器/障碍物/路线）；自车、地图、分类、交通灯、事件（运行日志）不可删除。 */
export function canDeleteNode(node: ObjectTreeNode | null | undefined, lockedIds: ReadonlySet<string>): { ok: boolean; reason?: string } {
  if (!node) return { ok: false, reason: '未选中对象' }
  if (node.disabled) return { ok: false, reason: '该节点不可删除' }
  if (
    node.kind === 'ego' ||
    node.kind === 'map' ||
    node.kind === 'category' ||
    node.kind === 'traffic-light' ||
    node.kind === 'event'
  ) {
    return { ok: false, reason: '该节点不可删除' }
  }
  if (node.entityId && lockedIds.has(node.entityId)) return { ok: false, reason: '该对象已锁定，不可删除' }
  return { ok: true }
}

/** 校验重命名：非空、≤50 字符、同级不重名。返回错误文案，通过返回 null。 */
export function validateEntityName(name: string, siblingNames: readonly string[]): string | null {
  const trimmed = name.trim()
  if (trimmed.length === 0) return '名称不能为空'
  if (trimmed.length > 50) return '名称不能超过 50 个字符'
  if (siblingNames.some((s) => s.trim() === trimmed)) return '同级已有同名对象'
  return null
}

/** 取节点在树中的同级显示名（去后缀前的原始标签，用于重命名判重）。 */
export function siblingNames(nodes: ObjectTreeNode[], nodeId: string): string[] {
  const parent = findParentNode(nodes, nodeId)
  const siblings = parent ? ((parent.children as ObjectTreeNode[] | undefined) ?? []) : nodes
  return siblings
    .filter((n) => String(n.id) !== nodeId && !n.disabled)
    .map((n) => baseLabelOf(n))
}

/** 节点标签去掉“（已选/已隐藏/已锁定/挂载）”等状态后缀后的基础名。 */
export function baseLabelOf(node: ObjectTreeNode): string {
  return node.label
    .replace(/（已选）/g, '')
    .replace(/（已隐藏）/g, '')
    .replace(/（已锁定）/g, '')
    .replace(/ · .* km\/h$/, '')
    .replace(/（已挂载到.*）$/, '')
    .trim()
}

/** 递归找节点。 */
export function findTreeNode(nodes: ObjectTreeNode[], id: string): ObjectTreeNode | null {
  for (const node of nodes) {
    if (String(node.id) === id) return node
    const found = node.children ? findTreeNode(node.children as ObjectTreeNode[], id) : null
    if (found) return found
  }
  return null
}

/** 递归找父节点（顶层节点返回 null）。 */
export function findParentNode(nodes: ObjectTreeNode[], id: string): ObjectTreeNode | null {
  for (const node of nodes) {
    const children = (node.children as ObjectTreeNode[] | undefined) ?? []
    if (children.some((c) => String(c.id) === id)) return node
    const found = findParentNode(children, id)
    if (found) return found
  }
  return null
}

/** 深度优先展平（Shift 多选定范围用；跳过 disabled 占位节点）。 */
export function flattenTreeNodes(nodes: ObjectTreeNode[]): ObjectTreeNode[] {
  const out: ObjectTreeNode[] = []
  for (const node of nodes) {
    if (!node.disabled) out.push(node)
    if (node.children) out.push(...flattenTreeNodes(node.children as ObjectTreeNode[]))
  }
  return out
}

/**
 * 拖拽规则（A51）。drag 必须是可拖节点；落点类型必须在目标的
 * allowedDropTargets 内；再按种类收紧：
 * - 传感器 inner 只允许落到自车/NPC 上（换挂）；
 * - before/after 只允许同种同级排序（NPC/路线/障碍物/行人/非机动车各自组内）。
 */
export function canDrop(
  drag: ObjectTreeNode | null | undefined,
  target: ObjectTreeNode | null | undefined,
  dropType: DropType,
  lockedIds: ReadonlySet<string> = new Set(),
): { ok: boolean; reason?: string } {
  if (!drag || !target) return { ok: false, reason: '拖拽对象无效' }
  if (String(drag.id) === String(target.id)) return { ok: false, reason: '不能拖到自身上' }
  if (!drag.draggable) return { ok: false, reason: '该对象不可拖拽' }
  if (drag.entityId && lockedIds.has(drag.entityId)) return { ok: false, reason: '该对象已锁定，不可拖拽' }
  if (!(target.allowedDropTargets ?? []).includes(dropType)) {
    return { ok: false, reason: '该位置不接受这种拖拽' }
  }
  if (drag.kind === 'sensor') {
    if (dropType !== 'inner') return { ok: false, reason: '传感器只能拖到车辆上换挂' }
    if (target.kind !== 'ego' && target.kind !== 'npc') return { ok: false, reason: '传感器只能挂载到车辆上' }
    return { ok: true }
  }
  if (dropType === 'inner') {
    // inner 只用于：NPC 拖到交通车辆分类（追加到末尾）。
    if (drag.kind === 'npc' && target.id === 'cat-npc') return { ok: true }
    return { ok: false, reason: '该位置不接受拖入' }
  }
  // before/after：只允许同种同级排序。
  if (drag.kind !== target.kind) return { ok: false, reason: '只能在同类对象之间排序' }
  return { ok: true }
}

/** 纯函数：把 dragId 从列表中取出，按 dropType 插到 dropId 前/后/末尾。 */
export function reorderIds(
  ids: readonly string[],
  dragId: string,
  dropId: string | null,
  dropType: DropType,
): string[] {
  const rest = ids.filter((id) => id !== dragId)
  if (dropType === 'inner' || dropId === null) {
    return [...rest, dragId]
  }
  const idx = rest.indexOf(dropId)
  if (idx < 0) return [...rest, dragId]
  return dropType === 'before'
    ? [...rest.slice(0, idx), dragId, ...rest.slice(idx)]
    : [...rest.slice(0, idx + 1), dragId, ...rest.slice(idx + 1)]
}

/**
 * 删除后选中迁移：优先父节点，其次下一兄弟节点，否则 null。
 * （删除多个时按删除前选中节点的父节点/下一兄弟计算。）
 */
export function nextSelectionAfterDelete(
  nodes: ObjectTreeNode[],
  deletedIds: ReadonlySet<string>,
  selectedId: string | null,
): string | null {
  if (!selectedId || !deletedIds.has(selectedId)) return selectedId
  const parent = findParentNode(nodes, selectedId)
  if (parent) return String(parent.id)
  const siblings = nodes.filter((n) => !deletedIds.has(String(n.id)))
  const idx = nodes.findIndex((n) => String(n.id) === selectedId)
  const next = siblings[Math.min(Math.max(idx, 0), siblings.length - 1)]
  return next ? String(next.id) : null
}
