import { describe, expect, it } from 'vitest'
import { createAuthoringWriteRegistry, beginAuthoringCheck, beginAuthoringWrite, finishAuthoringCheck, finishAuthoringWrite, interruptAuthoringWrite, operationState } from './authoringWriteState'

describe('会话未决写事务登记', () => {
  it('提交目标深克隆，未知不能重开；只读未找到或内容不符仍保持锁', () => {
    const registry = createAuthoringWriteRegistry(), state = registry<{name:string;config:{mass:number}}>('car'), target = {name:'原提交',config:{mass:1800}}
    const generation = beginAuthoringWrite(state,target);target.config.mass=2000;expect(state.target?.config.mass).toBe(1800)
    finishAuthoringWrite(state,generation,'unknown');expect(()=>beginAuthoringWrite(state,target)).toThrow('禁止重复提交')
    let check = beginAuthoringCheck(state);expect(operationState(state)).toEqual({pending:true,unknown:true});finishAuthoringCheck(state,check,false,'未找到，不代表未执行')
    expect(state.phase).toBe('unknown');expect(registry('car')).toBe(state)
    check=beginAuthoringCheck(state);finishAuthoringCheck(state,check,true,'精确匹配');expect(state.phase).toBe('confirmed');expect(()=>beginAuthoringWrite(state,target)).not.toThrow()
  })
  it('退出在途操作保留未知，迟到确认或旧核对回执不能解除新代锁', () => {
    const state=createAuthoringWriteRegistry()<{id:string}>('write'),generation=beginAuthoringWrite(state,{id:'original'})
    interruptAuthoringWrite(state);expect(state.phase).toBe('unknown');expect(finishAuthoringWrite(state,generation,'confirmed')).toBe(false)
    const check=beginAuthoringCheck(state);interruptAuthoringWrite(state);expect(finishAuthoringCheck(state,check,true)).toBe(false);expect(state.phase).toBe('unknown')
  })
  it('64项有界，满时不淘汰未决目标；完成项才允许回收', () => {
    const registry=createAuthoringWriteRegistry(),states=Array.from({length:64},(_,i)=>registry<{id:number}>('s'+i))
    states.forEach((state,i)=>finishAuthoringWrite(state,beginAuthoringWrite(state,{id:i}),'unknown'))
    const blocked=registry('overflow');expect(blocked.phase).toBe('blocked');expect(blocked.target).toBeNull();expect(Object.isFrozen(blocked)).toBe(true);expect(()=>beginAuthoringWrite(blocked,{})).toThrow('禁止重复提交');expect(registry('another-overflow')).toBe(blocked);expect(registry<{id:number}>('s0').target?.id).toBe(0)
    finishAuthoringCheck(states[0],beginAuthoringCheck(states[0]),true);expect(()=>registry('new')).not.toThrow();expect(registry('s1')).toBe(states[1])
  })
  it('已回收句柄不能在登记外发起写入，重新获取scope才创建受跟踪操作',()=>{
    const registry=createAuthoringWriteRegistry(1),old=registry('old');registry('new');expect(old.phase).toBe('blocked');expect(()=>beginAuthoringWrite(old,{})).toThrow('禁止重复提交')
    const next=registry('old');expect(next).not.toBe(old);expect(next.phase).toBe('idle');const id=beginAuthoringWrite(next,{exact:'target'});finishAuthoringWrite(next,id,'unknown');expect(registry('old')).toBe(next)
  })
})
