import { describe, expect, it } from 'vitest'
import {
  baseLabelOf,
  buildObjectTree,
  canDrop,
  entityIdOfNode,
  filterObjectTree,
  findTreeNode,
  flattenTreeNodes,
  nextSelectionAfterDelete,
  reorderIds,
  siblingNames,
  snapshotEntityIdOfNode,
  validateEntityName,
} from './objectTree'
import { fakeRunState } from '../../../test-helpers'

const ui = { hiddenNpcIds: new Set<string>(), lockedIds: new Set<string>() }
const opts = { isCarla: false, routeSet: false }

function npcChildren(tree: ReturnType<typeof buildObjectTree>) {
  return tree.find((n) => n.id === 'cat-npc')?.children ?? []
}

describe('buildObjectTree', () => {
  it('未连接时只有地图/自车占位，无 NPC 与事件', () => {
    const tree = buildObjectTree(null, ui, { isCarla: false, routeSet: false })
    const labels = tree.map((n) => n.label)
    expect(labels).toContain('Town03 · 城市路口（未连接）')
    expect(tree.find((n) => n.id === 'cat-npc')?.children?.[0].label).toBe('暂无交通车辆')
    expect(tree.find((n) => n.id === 'cat-event')?.children?.[0].label).toBe('暂无事件')
  })

  it('有状态时生成地图/自车/NPC/传感器/事件节点', () => {
    const tree = buildObjectTree(fakeRunState(), ui, { isCarla: false, routeSet: true })
    const npc = tree.find((n) => n.id === 'cat-npc')
    expect(npc?.children).toHaveLength(2)
    expect(npc?.children?.[0].label).toContain('sedan npc-1')
    const ego = tree.find((n) => n.id === 'ego')
    expect(ego?.label).toContain('Ferrari 488')
    const sensor = tree.find((n) => n.id === 'cat-sensor')
    expect(sensor?.children?.map((c) => c.label).join(' ')).toContain('LiDAR · ok')
    const events = tree.find((n) => n.id === 'cat-event')
    expect(events?.children).toHaveLength(2)
    const map = tree.find((n) => n.id === 'map')
    expect(map?.children).toHaveLength(4)
    expect(map?.children?.[0].label).toContain('交通灯 1')
  })

  it('CARLA 模式自车显示 Tesla Model 3', () => {
    const tree = buildObjectTree(fakeRunState(), ui, { isCarla: true, routeSet: false })
    expect(tree.find((n) => n.id === 'ego')?.label).toContain('Tesla Model 3')
  })

  it('隐藏/锁定以后缀标示', () => {
    const tree = buildObjectTree(fakeRunState(), {
      hiddenNpcIds: new Set(['npc-1']),
      lockedIds: new Set(['npc-2']),
    }, { isCarla: false, routeSet: false })
    const npc = tree.find((n) => n.id === 'cat-npc')
    expect(npc?.children?.[0].label).toContain('（已隐藏）')
    expect(npc?.children?.[1].label).toContain('（已锁定）')
  })

  it('行人/非机动车/障碍物为空时给出来源说明，不造假实体', () => {
    const tree = buildObjectTree(fakeRunState(), ui, { isCarla: false, routeSet: false })
    expect(tree.find((n) => n.id === 'cat-pedestrian')?.children?.[0].label).toContain('Demo 未生成行人')
    expect(tree.find((n) => n.id === 'cat-obstacle')?.children?.[0].label).toBe('暂无障碍物')
  })
})

describe('filterObjectTree', () => {
  it('空查询返回原树；命中子节点时保留其分类', () => {
    const tree = buildObjectTree(fakeRunState(), ui, { isCarla: false, routeSet: false })
    expect(filterObjectTree(tree, '')).toBe(tree)
    const filtered = filterObjectTree(tree, 'npc-2')
    expect(filtered.map((n) => n.id)).toEqual(['cat-npc'])
    expect(filtered[0].children).toHaveLength(1)
  })

  it('命中分类名时保留整支', () => {
    const tree = buildObjectTree(fakeRunState(), ui, { isCarla: false, routeSet: false })
    const filtered = filterObjectTree(tree, '传感器')
    expect(filtered.map((n) => n.id)).toEqual(['cat-sensor'])
    expect(filtered[0].children).toHaveLength(3)
  })
})

describe('entityIdOfNode', () => {
  it('ego / NPC 解析出实体 id，其他节点返回 null', () => {
    expect(entityIdOfNode({ id: 'ego', label: '', kind: 'ego' })).toBe('ego')
    expect(
      entityIdOfNode({ id: 'npc-npc-1', label: '', kind: 'npc', entityId: 'npc-1' }),
    ).toBe('npc-1')
    expect(entityIdOfNode({ id: 'cat-sensor', label: '', kind: 'category' })).toBeNull()
    expect(entityIdOfNode(null)).toBeNull()
  })
})

describe('P06 草稿叠加 buildObjectTree', () => {
  it('重命名覆盖标签（速度后缀保留），未重命名节点不受影响', () => {
    const tree = buildObjectTree(fakeRunState(), ui, opts, {
      names: new Map([['npc-npc-1', '头车']]),
    })
    const children = npcChildren(tree)
    expect(children[0].label).toContain('头车')
    expect(children[0].label).toContain('km/h')
    expect(children[1].label).toContain('npc-2')
  })

  it('删除的节点不再出现，整组删空时留“已删除”占位', () => {
    const tree = buildObjectTree(fakeRunState(), ui, opts, {
      deletedIds: new Set(['npc-npc-1']),
    })
    expect(npcChildren(tree)).toHaveLength(1)
    expect(npcChildren(tree)[0].label).toContain('npc-2')
    const allDeleted = buildObjectTree(fakeRunState(), ui, opts, {
      deletedIds: new Set(['npc-npc-1', 'npc-npc-2']),
    })
    expect(npcChildren(allDeleted)[0].label).toContain('已删除 2 个')
    expect(npcChildren(allDeleted)[0].disabled).toBe(true)
  })

  it('草稿顺序重排 NPC，列表外的按原顺序追加', () => {
    const tree = buildObjectTree(fakeRunState(), ui, opts, {
      order: new Map([['cat-npc', ['npc-npc-2', 'npc-npc-1']]]),
    })
    expect(npcChildren(tree).map((n) => n.id)).toEqual(['npc-npc-2', 'npc-npc-1'])
  })

  it('传感器换挂后标签注明挂载目标', () => {
    const tree = buildObjectTree(fakeRunState(), ui, opts, {
      sensorMounts: new Map([['sensor-lidar', 'npc-1']]),
    })
    const sensor = tree.find((n) => n.id === 'cat-sensor')
    expect(sensor?.children?.find((c) => c.id === 'sensor-lidar')?.label).toContain('已挂载到 npc-1')
    expect(sensor?.children?.find((c) => c.id === 'sensor-camera')?.label).not.toContain('已挂载到')
  })

  it('无草稿时行为与 P03 一致（标签/数量不变）', () => {
    const tree = buildObjectTree(fakeRunState(), ui, opts)
    expect(npcChildren(tree)).toHaveLength(2)
    expect(npcChildren(tree)[0].label).toContain('sedan npc-1')
  })
})

describe('validateEntityName', () => {
  it('空名、超长、同级重名都拒绝；合法名通过', () => {
    expect(validateEntityName('  ', ['a'])).toBe('名称不能为空')
    expect(validateEntityName('x'.repeat(51), [])).toBe('名称不能超过 50 个字符')
    expect(validateEntityName('头车', ['头车', '尾车'])).toBe('同级已有同名对象')
    expect(validateEntityName('头车', ['尾车'])).toBeNull()
    expect(validateEntityName('  头车  ', [])).toBeNull()
  })

  it('siblingNames 取同级基础名（去掉速度/状态后缀）', () => {
    const tree = buildObjectTree(fakeRunState(), ui, opts)
    expect(siblingNames(tree, 'npc-npc-1')).toContain('van npc-2')
    expect(baseLabelOf({ id: 'x', label: 'sedan npc-1 · 18 km/h（已隐藏）', kind: 'npc' })).toBe('sedan npc-1')
  })
})

describe('canDrop 拖拽规则', () => {
  const tree = buildObjectTree(fakeRunState(), ui, opts)
  const npc1 = findTreeNode(tree, 'npc-npc-1')!
  const npc2 = findTreeNode(tree, 'npc-npc-2')!
  const sensor = findTreeNode(tree, 'sensor-lidar')!
  const ego = findTreeNode(tree, 'ego')!
  const catNpc = findTreeNode(tree, 'cat-npc')!
  const route = findTreeNode(tree, 'route-demo')!
  const event = findTreeNode(tree, 'event-ev-1')!

  it('NPC 同级排序允许；拖到自身/非同类拒绝', () => {
    expect(canDrop(npc1, npc2, 'before').ok).toBe(true)
    expect(canDrop(npc1, npc1, 'before').ok).toBe(false)
    expect(canDrop(npc1, sensor, 'before').ok).toBe(false)
    expect(canDrop(npc1, catNpc, 'inner').ok).toBe(true)
  })

  it('传感器只能 inner 落到自车/NPC 上换挂', () => {
    expect(canDrop(sensor, ego, 'inner').ok).toBe(true)
    expect(canDrop(sensor, npc1, 'inner').ok).toBe(true)
    expect(canDrop(sensor, npc1, 'before').ok).toBe(false)
    expect(canDrop(sensor, catNpc, 'inner').ok).toBe(false)
  })

  it('不可拖节点（自车/事件/分类）与锁定节点拒绝', () => {
    expect(canDrop(ego, npc1, 'before').ok).toBe(false)
    expect(canDrop(event, npc1, 'before').ok).toBe(false)
    expect(canDrop(npc1, npc2, 'before', new Set(['npc-1'])).ok).toBe(false)
    expect(canDrop(route, route, 'after').ok).toBe(false)
  })
})

describe('reorderIds', () => {
  it('before/after/inner 移动位置正确；不存在的 dropId 追加末尾', () => {
    expect(reorderIds(['a', 'b', 'c'], 'c', 'a', 'before')).toEqual(['c', 'a', 'b'])
    expect(reorderIds(['a', 'b', 'c'], 'a', 'c', 'after')).toEqual(['b', 'c', 'a'])
    expect(reorderIds(['a', 'b', 'c'], 'a', null, 'inner')).toEqual(['b', 'c', 'a'])
    expect(reorderIds(['a', 'b'], 'a', 'zzz', 'before')).toEqual(['b', 'a'])
  })
})

describe('nextSelectionAfterDelete', () => {
  it('被删选中优先移到父节点；顶层被删移到下一兄弟；未删保持原选中', () => {
    const tree = buildObjectTree(fakeRunState(), ui, opts)
    expect(nextSelectionAfterDelete(tree, new Set(['npc-npc-1']), 'npc-npc-1')).toBe('cat-npc')
    expect(nextSelectionAfterDelete(tree, new Set(['map']), 'map')).toBe('ego')
    expect(nextSelectionAfterDelete(tree, new Set(['npc-npc-1']), 'npc-npc-2')).toBe('npc-npc-2')
  })
})

describe('findTreeNode / flattenTreeNodes / snapshotEntityIdOfNode', () => {
  it('递归查找与展平跳过 disabled 占位', () => {
    const tree = buildObjectTree(null, ui, opts)
    expect(findTreeNode(tree, 'ego')?.kind).toBe('ego')
    expect(findTreeNode(tree, 'no-such')).toBeNull()
    const flat = flattenTreeNodes(tree)
    expect(flat.map((n) => String(n.id))).not.toContain('npc-empty')
    expect(flat[0].id).toBe('map')
  })

  it('节点 → 快照实体 id 映射', () => {
    expect(snapshotEntityIdOfNode({ id: 'ego', label: '', kind: 'ego' })).toBe('ego')
    expect(snapshotEntityIdOfNode({ id: 'npc-npc-1', label: '', kind: 'npc', entityId: 'npc-1' })).toBe('npc-1')
    expect(snapshotEntityIdOfNode({ id: 'sensor-lidar', label: '', kind: 'sensor', entityId: 'lidar' })).toBe('sensor-lidar-ego')
    expect(snapshotEntityIdOfNode({ id: 'route-demo', label: '', kind: 'route' })).toBe('route-demo')
    expect(snapshotEntityIdOfNode({ id: 'event-1', label: '', kind: 'event', entityId: '1' })).toBeNull()
  })
})
