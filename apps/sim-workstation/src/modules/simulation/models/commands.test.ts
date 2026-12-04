/**
 * src/modules/simulation/models/commands.test.ts — P07 命令/历史机制测试。
 * 纯逻辑测试（不依赖 Vue/Pinia/Three.js）。
 */
import { describe, expect, it } from 'vitest'
import {
  COMMAND_STACK_LIMIT,
  CommandStack,
  clampToBounds,
  createCommand,
  createCompositeCommand,
  isWithinBounds,
  measureDistanceM,
  snapAngleDeg,
} from './commands'

function counterCommand(label: string, state: { value: number }, delta: number) {
  return createCommand(
    label,
    'test',
    () => {
      state.value += delta
    },
    () => {
      state.value -= delta
    },
  )
}

describe('CommandStack', () => {
  it('执行 → 撤销 → 重做，值与 canUndo/canRedo 同步', () => {
    const stack = new CommandStack()
    const state = { value: 0 }
    expect(stack.canUndo).toBe(false)
    expect(stack.canRedo).toBe(false)
    stack.execute(counterCommand('加 1', state, 1))
    expect(state.value).toBe(1)
    expect(stack.canUndo).toBe(true)
    expect(stack.canRedo).toBe(false)
    expect(stack.undo()).toBe(true)
    expect(state.value).toBe(0)
    expect(stack.canUndo).toBe(false)
    expect(stack.canRedo).toBe(true)
    expect(stack.redo()).toBe(true)
    expect(state.value).toBe(1)
    expect(stack.canRedo).toBe(false)
  })

  it('空栈撤销/重做返回 false，不抛错', () => {
    const stack = new CommandStack()
    expect(stack.undo()).toBe(false)
    expect(stack.redo()).toBe(false)
  })

  it('P12 clear()：清空已执行/已撤销历史与 droppedCount，不执行 undo', () => {
    const stack = new CommandStack(2)
    const state = { value: 0 }
    stack.execute(counterCommand('加 1', state, 1))
    stack.execute(counterCommand('加 2', state, 2))
    stack.execute(counterCommand('加 3', state, 3)) // 超限丢弃 1 条
    stack.undo()
    expect(stack.droppedCount).toBe(1)
    expect(stack.history.length).toBe(2) // 已执行 1 条（加 2）+ 已撤销 1 条（加 3）
    stack.clear()
    expect(stack.canUndo).toBe(false)
    expect(stack.canRedo).toBe(false)
    expect(stack.history).toEqual([])
    expect(stack.droppedCount).toBe(0)
    // 不执行 undo：state 保持在 clear 前的值。
    expect(state.value).toBe(3)
  })

  it('执行新命令清空 Redo 栈（分支后旧重做不可用）', () => {
    const stack = new CommandStack()
    const state = { value: 0 }
    stack.execute(counterCommand('加 1', state, 1))
    stack.execute(counterCommand('加 2', state, 2))
    stack.undo()
    expect(state.value).toBe(1)
    expect(stack.canRedo).toBe(true)
    stack.execute(counterCommand('加 10', state, 10))
    expect(state.value).toBe(11)
    expect(stack.canRedo).toBe(false)
    expect(stack.redo()).toBe(false)
  })

  it('上限 100 条：超限丢弃最旧命令，droppedCount 累计', () => {
    const stack = new CommandStack(3)
    const state = { value: 0 }
    for (let i = 0; i < 5; i++) stack.execute(counterCommand(`加 1 #${i}`, state, 1))
    expect(state.value).toBe(5)
    expect(stack.droppedCount).toBe(2)
    expect(stack.undoCount).toBe(3)
    stack.undo()
    stack.undo()
    stack.undo()
    expect(state.value).toBe(2)
    expect(stack.canUndo).toBe(false)
  })

  it('默认上限为 100 条', () => {
    expect(COMMAND_STACK_LIMIT).toBe(100)
    const stack = new CommandStack()
    expect(stack.undoCount).toBe(0)
  })

  it('批量命令：执行按顺序、撤销按逆序', () => {
    const stack = new CommandStack()
    const log: string[] = []
    const a = createCommand(
      'A',
      'test',
      () => log.push('A'),
      () => log.push('undo-A'),
    )
    const b = createCommand(
      'B',
      'test',
      () => log.push('B'),
      () => log.push('undo-B'),
    )
    stack.execute(createCompositeCommand('批量 A+B', [a, b]))
    expect(log).toEqual(['A', 'B'])
    stack.undo()
    expect(log).toEqual(['A', 'B', 'undo-B', 'undo-A'])
  })

  it('jumpTo：点击历史回到任意一步（撤销与重做双向）', () => {
    const stack = new CommandStack()
    const state = { value: 0 }
    stack.execute(counterCommand('加 1', state, 1))
    stack.execute(counterCommand('加 2', state, 2))
    stack.execute(counterCommand('加 4', state, 4))
    expect(stack.history.map((h) => h.state)).toEqual(['done', 'done', 'done'])
    expect(stack.jumpTo(1)).toBe(1)
    expect(state.value).toBe(1)
    expect(stack.history.map((h) => h.state)).toEqual(['done', 'undone', 'undone'])
    expect(stack.jumpTo(3)).toBe(3)
    expect(state.value).toBe(7)
    expect(stack.jumpTo(0)).toBe(0)
    expect(state.value).toBe(0)
    expect(stack.jumpTo(99)).toBe(3)
    expect(state.value).toBe(7)
    expect(stack.jumpTo(-5)).toBe(0)
  })

  it('历史条目含 label/kind/timestamp；onChange 在每次栈变化时触发', () => {
    const stack = new CommandStack()
    let calls = 0
    const off = stack.onChange(() => {
      calls += 1
    })
    const state = { value: 0 }
    stack.execute(counterCommand('加 1', state, 1))
    const entry = stack.history[0]
    expect(entry.label).toBe('加 1')
    expect(entry.kind).toBe('test')
    expect(entry.state).toBe('done')
    expect(typeof entry.timestamp).toBe('string')
    expect(calls).toBe(1)
    stack.undo()
    expect(calls).toBe(2)
    off()
    stack.redo()
    expect(calls).toBe(2)
  })

  it('execute() 抛错时命令不入栈', () => {
    const stack = new CommandStack()
    const bad = createCommand('坏命令', 'test', () => {
      throw new Error('执行失败')
    }, () => {})
    expect(() => stack.execute(bad)).toThrow('执行失败')
    expect(stack.canUndo).toBe(false)
    expect(stack.history).toEqual([])
  })
})

describe('snapAngleDeg', () => {
  it('默认按 15° 吸附', () => {
    expect(snapAngleDeg(7)).toBe(0)
    expect(snapAngleDeg(8)).toBe(15)
    expect(snapAngleDeg(22)).toBe(15)
    expect(snapAngleDeg(23)).toBe(30)
    expect(snapAngleDeg(-7)).toBe(0)
    expect(snapAngleDeg(-8)).toBe(-15)
    expect(snapAngleDeg(180)).toBe(180)
  })

  it('free=true（按住 Alt）时原样返回', () => {
    expect(snapAngleDeg(7.3, 15, true)).toBe(7.3)
    expect(snapAngleDeg(22.8, 15, true)).toBe(22.8)
  })
})

describe('measureDistanceM / isWithinBounds / clampToBounds', () => {
  it('两点距离（3-4-5 三角形）', () => {
    expect(measureDistanceM({ x: 0, y: 0 }, { x: 3, y: 4 })).toBe(5)
    expect(measureDistanceM({ x: 1, y: 1 }, { x: 1, y: 1 })).toBe(0)
  })

  it('边界 ±100 m：边界内通过、边界上通过、边界外拒绝', () => {
    expect(isWithinBounds(0, 0)).toBe(true)
    expect(isWithinBounds(100, -100)).toBe(true)
    expect(isWithinBounds(100.01, 0)).toBe(false)
    expect(isWithinBounds(0, -100.5)).toBe(false)
    expect(isWithinBounds(Number.NaN, 0)).toBe(false)
  })

  it('夹取到边界内', () => {
    expect(clampToBounds(150, -200)).toEqual({ x: 100, y: -100 })
    expect(clampToBounds(50, 50)).toEqual({ x: 50, y: 50 })
  })
})
