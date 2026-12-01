/**
 * P09 交通参与者测试（模型层）。
 * - 模型目录：行人/自行车程序化模型（明确标注，非真实扫描）
 * - 校验：按种类限速、触发条件、轨迹（与后端同规则，字段路径一致）
 * - 草稿创建：默认轨迹/触发/位姿
 * - validateSnapshot：traffic 循环的参与者校验
 * - captureSnapshot：draftTraffic 随快照保存（P12 接线）
 */
import { describe, expect, it } from 'vitest'
import {
  PARTICIPANT_MODEL_CATALOG,
  captureSnapshot,
  createDraftParticipant,
  defaultParticipantConfig,
  modelsForParticipantKind,
  validateParticipant,
  validateParticipantModel,
  validateParticipantSpeed,
  validateParticipantTrigger,
  validateSnapshot,
  validateTrajectory,
} from './scene'
import type { ParticipantEntity } from './scene'
import type { SceneEditState } from './types'
import { fakeRunState } from '../../../test-helpers'

function fakeEdit(overrides: Partial<SceneEditState> = {}): SceneEditState {
  return {
    name: 'Urban Intersection',
    mapId: 'Town03',
    environment: { weather: 'clear', friction: 0.8, timeOfDay: 'day' },
    traffic: { npcCount: 14, seed: 42, timeScale: 1 },
    ...overrides,
  }
}

function fakeParticipant(overrides: Partial<ParticipantEntity> = {}): ParticipantEntity {
  return {
    id: 'ped-1',
    kind: 'pedestrian',
    model: 'adult',
    pose: { x: 12, y: 3.5, yaw: 180 },
    speedMps: 1.2,
    behavior: 'crossing',
    trajectory: [{ x: 12, y: 3.5, z: 0 }, { x: -12, y: 3.5, z: 0 }],
    trigger: { type: 'time', atSeconds: 5 },
    loop: false,
    ...overrides,
  }
}

describe('参与者模型目录', () => {
  it('行人：成人/儿童；自行车：普通/电动；均为程序化模型，非真实扫描', () => {
    expect(modelsForParticipantKind('pedestrian').map((m) => m.id)).toEqual(['adult', 'child'])
    expect(modelsForParticipantKind('cyclist').map((m) => m.id)).toEqual(['standard', 'electric'])
    for (const m of PARTICIPANT_MODEL_CATALOG) {
      expect(m.source).toContain('程序化模型，非真实扫描')
    }
  })

  it('validateParticipantModel：种类与模型不匹配时拒绝', () => {
    expect(validateParticipantModel('adult', 'pedestrian')).toBeNull()
    expect(validateParticipantModel('standard', 'cyclist')).toBeNull()
    expect(validateParticipantModel('standard', 'pedestrian')).toContain('不能用作行人')
    expect(validateParticipantModel('adult', 'cyclist')).toContain('不能用作自行车')
    expect(validateParticipantModel('nope', 'pedestrian')).toContain('未知模型')
  })
})

describe('参与者速度校验（按种类限速，A68）', () => {
  it('行人 0–3 m/s，自行车 0–10 m/s，车辆 0–60 m/s', () => {
    expect(validateParticipantSpeed('pedestrian', 3)).toBeNull()
    expect(validateParticipantSpeed('pedestrian', 3.01)).toContain('不能超过 3 m/s')
    expect(validateParticipantSpeed('cyclist', 10)).toBeNull()
    expect(validateParticipantSpeed('cyclist', 10.01)).toContain('不能超过 10 m/s')
    expect(validateParticipantSpeed('vehicle', 60)).toBeNull()
    expect(validateParticipantSpeed('vehicle', 61)).toContain('不能超过 60 m/s')
  })

  it('负数与非有限值拒绝', () => {
    expect(validateParticipantSpeed('pedestrian', -1)).toContain('不能为负数')
    expect(validateParticipantSpeed('pedestrian', Number.NaN)).toContain('不能为负数')
  })
})

describe('触发条件校验', () => {
  it('none/time/distance/manual 四种通过；未知类型拒绝', () => {
    expect(validateParticipantTrigger(null)).toBeNull()
    expect(validateParticipantTrigger({ type: 'none' })).toBeNull()
    expect(validateParticipantTrigger({ type: 'time', atSeconds: 5 })).toBeNull()
    expect(validateParticipantTrigger({ type: 'distance', withinM: 5 })).toBeNull()
    expect(validateParticipantTrigger({ type: 'manual' })).toBeNull()
    expect(validateParticipantTrigger({ type: 'voice' })).toContain('不支持的触发类型')
  })

  it('time 的 atSeconds 必须 ≥ 0；distance 的 withinM 必须 > 0', () => {
    expect(validateParticipantTrigger({ type: 'time', atSeconds: -1 })).toContain('atSeconds')
    expect(validateParticipantTrigger({ type: 'time' })).toContain('atSeconds')
    expect(validateParticipantTrigger({ type: 'distance', withinM: 0 })).toContain('withinM')
    expect(validateParticipantTrigger({ type: 'distance' })).toContain('withinM')
  })
})

describe('轨迹校验', () => {
  it('空轨迹合法（静止）；非法航点逐个报告字段路径', () => {
    expect(validateTrajectory([])).toEqual([])
    expect(validateTrajectory(null)).toEqual([])
    const issues = validateTrajectory([{ x: 150, y: 0 }, { x: 1 }], 'trajectory')
    expect(issues.map((i) => i.field)).toEqual(['trajectory[0]', 'trajectory[1]'])
  })

  it('超过 100 个航点拒绝', () => {
    const many = Array.from({ length: 101 }, (_, i) => ({ x: i, y: 0 }))
    expect(validateTrajectory(many).some((i) => i.message.includes('100'))).toBe(true)
  })
})

describe('validateParticipant（单实体全量校验）', () => {
  it('合法参与者无问题', () => {
    expect(validateParticipant(fakeParticipant())).toEqual([])
  })

  it('行人超速、坏触发、坏轨迹分别报告字段路径', () => {
    const issues = validateParticipant(
      fakeParticipant({
        speedMps: 5,
        trigger: { type: 'voice' },
        trajectory: [{ x: 200, y: 0, z: 0 }],
      }),
    )
    const fields = issues.map((i) => i.field)
    expect(fields).toContain('participant.speedMps')
    expect(fields).toContain('participant.trigger')
    expect(fields).toContain('participant.trajectory[0]')
  })
})

describe('草稿参与者默认配置', () => {
  it('行人默认：穿行 12→-12，1.2 m/s，时间触发 5s', () => {
    const cfg = defaultParticipantConfig('pedestrian')
    expect(cfg.speedMps).toBe(1.2)
    expect(cfg.behavior).toBe('crossing')
    expect(cfg.trigger).toEqual({ type: 'time', atSeconds: 5 })
    expect(cfg.trajectory).toHaveLength(2)
  })

  it('自行车默认：沿路 20→-20，3 m/s，时间触发 3s', () => {
    const cfg = defaultParticipantConfig('cyclist')
    expect(cfg.speedMps).toBe(3)
    expect(cfg.behavior).toBe('cruise')
    expect(cfg.trigger).toEqual({ type: 'time', atSeconds: 3 })
  })

  it('createDraftParticipant：pose = 轨迹起点，朝向轨迹方向', () => {
    const p = createDraftParticipant('draft-ped-1', 'pedestrian', 'adult')
    expect(p.pose.x).toBe(12)
    expect(p.pose.y).toBe(3.5)
    expect(p.pose.yaw).toBe(180)
    expect(p.loop).toBe(false)
  })
})

describe('validateSnapshot 参与者校验（与后端同规则）', () => {
  it('合法快照无参与者问题', () => {
    const snap = captureSnapshot(fakeEdit(), fakeRunState())
    expect(validateSnapshot(snap)).toEqual([])
  })

  it('行人超速 / 坏触发 / 越界航点在 traffic[i] 路径上报', () => {
    const snap = captureSnapshot(fakeEdit(), fakeRunState())
    const bad = JSON.parse(JSON.stringify(snap)) as ReturnType<typeof captureSnapshot>
    bad.traffic = [
      fakeParticipant({ speedMps: 5 }),
      fakeParticipant({ id: 'ped-2', trigger: { type: 'voice' } }),
      fakeParticipant({ id: 'ped-3', trajectory: [{ x: 200, y: 0, z: 0 }] }),
    ]
    const issues = validateSnapshot(bad)
    const fields = issues.map((i) => i.field)
    expect(fields).toContain('traffic[0].speedMps')
    expect(fields).toContain('traffic[1].trigger')
    expect(fields).toContain('traffic[2].trajectory[0]')
  })
})

describe('captureSnapshot draftTraffic（P12 接线）', () => {
  it('草稿参与者追加进快照 traffic，含轨迹/触发/循环', () => {
    const draft = createDraftParticipant('draft-ped-1', 'pedestrian', 'adult')
    const snap = captureSnapshot(fakeEdit(), fakeRunState(), { draftTraffic: [draft] })
    const found = (snap.traffic ?? []).find((p) => p.id === 'draft-ped-1')
    expect(found).toBeDefined()
    expect(found?.kind).toBe('pedestrian')
    expect(found?.trajectory).toHaveLength(2)
    expect(found?.trigger).toEqual({ type: 'time', atSeconds: 5 })
    expect(found?.loop).toBe(false)
  })

  it('无 draftTraffic 时快照 traffic 只有实时 NPC', () => {
    const snap = captureSnapshot(fakeEdit(), fakeRunState())
    expect((snap.traffic ?? []).every((p) => p.kind === 'vehicle')).toBe(true)
  })
})
