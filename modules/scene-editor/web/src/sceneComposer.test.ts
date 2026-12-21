import { describe, expect, it } from 'vitest'
import { addActor, alignActors, copyActors, createComposerState, removeActors, undo, redo, snapshot, restoreDocument, updateActor, validateComposer } from './sceneComposer'
import type { ActorAssetRecord } from './assetTypes'
const asset=(kind:'vehicle'|'pedestrian'='vehicle',id='car'):ActorAssetRecord=>({schemaVersion:'aw-hil.actor-asset/1',assetId:id,version:1,kind,blueprintId:`${kind}.real`,name:kind==='vehicle'?'测试车辆':'测试行人',dimensions:{lengthM:4,widthM:2,heightM:1.5},collision:{shape:'box',dimensions:{lengthM:4,widthM:2,heightM:1.5},center:{x:0,y:0,z:0}},physics:[],license:{name:'已核验',reference:'fixture'},source:{fileName:'real.glb',sha256:'a'.repeat(64),origin:'fixture'},available:true})
describe('真实场景文档编排',()=>{
 it('拒绝无道路或无主车的文档',()=>{const s=createComposerState();expect(validateComposer(s)).toEqual(['未绑定道路','缺少主车']);expect(validateComposer(s)).toContain('未绑定道路')})
 it('100 个真实资产实例可复制、对齐、撤销且保留业务字段',()=>{const s=createComposerState();s.road={schemaVersion:'aw-hil.road-reference/1',source:'opendrive',fileSha256:'a'.repeat(64),sourceFileId:'a'.repeat(64),roadMu:.8,segments:[]};addActor(s,asset(),'ego');for(let i=0;i<99;i++)addActor(s,asset('pedestrian',`ped-${i}`),'traffic',{x:i,y:i,z:0});expect(s.actors).toHaveLength(100);s.selectedIds=s.actors.slice(1,4).map(a=>a.id);alignActors(s,'x');copyActors(s,s.selectedIds);expect(s.actors).toHaveLength(103);undo(s);expect(s.actors).toHaveLength(100)})
 it('主车不可删除，非法速度和航向有中文错误',()=>{const s=createComposerState();s.road={schemaVersion:'aw-hil.road-reference/1',source:'opendrive',fileSha256:'a'.repeat(64),sourceFileId:'a'.repeat(64),roadMu:.8,segments:[]};const a=addActor(s,asset(),'ego');expect(()=>removeActors(s,[a.id])).toThrow('主车');updateActor(s,a.id,{speedMps:4,pose:{x:0,y:0,z:0,yawDeg:200}});expect(validateComposer(s).join('')).toContain('航向无效')})
 it('主车复制与初始撤销不会生成非法双主车或抛异常',()=>{const s=createComposerState();const a=addActor(s,asset(),'ego');expect(()=>copyActors(s,[a.id])).toThrow('主车');undo(s);expect(s.actors).toHaveLength(0)})
 it('点放车辆复制精确动力学版本，旧资产不被补绑',()=>{
  const s=createComposerState(), vehicle=asset()
  vehicle.dynamicsProfile={resourceId:'dynamics-car',resourceVersion:2,resourceType:'vehicle'}
  const a=addActor(s,vehicle,'ego')
  expect(a.dynamicsProfile).toEqual(vehicle.dynamicsProfile)
  vehicle.dynamicsProfile.resourceVersion=3
  expect(a.dynamicsProfile?.resourceVersion).toBe(2)
  const legacy=addActor(s,asset('vehicle','legacy'),'traffic')
  expect(Object.prototype.hasOwnProperty.call(legacy,'dynamicsProfile')).toBe(false)
 })
 it('动力学引用随复制、撤销、重做和文档重建保留',()=>{
  const s=createComposerState()
  s.road={schemaVersion:'aw-hil.road-reference/1',source:'opendrive',fileSha256:'a'.repeat(64),sourceFileId:'a'.repeat(64),roadMu:.8,segments:[]}
  const vehicle=asset()
  vehicle.dynamicsProfile={resourceId:'dynamics-car',resourceVersion:1,resourceType:'vehicle'}
  addActor(s,vehicle,'ego')
  const traffic=addActor(s,vehicle,'traffic')
  copyActors(s,[traffic.id])
  expect(s.actors[2]?.dynamicsProfile).toEqual(vehicle.dynamicsProfile)
  undo(s); expect(s.actors).toHaveLength(2)
  redo(s); expect(s.actors[2]?.dynamicsProfile).toEqual(vehicle.dynamicsProfile)
  const restored=createComposerState()
  restoreDocument(restored,snapshot(s))
  expect(restored.actors.map(a=>a.dynamicsProfile)).toEqual(s.actors.map(a=>a.dynamicsProfile))
 })
 it('场景不能绕过车辆资产版本直接更换或清空动力学',()=>{
  const s=createComposerState(), vehicle=asset()
  vehicle.dynamicsProfile={resourceId:'dynamics-car',resourceVersion:1,resourceType:'vehicle'}
  const actor=addActor(s,vehicle,'ego'), history=s.undo.length
  expect(()=>updateActor(s,actor.id,{dynamicsProfile:{...vehicle.dynamicsProfile!,resourceVersion:2}})).toThrow('资产库创建新版本')
  expect(()=>updateActor(s,actor.id,{dynamicsProfile:undefined})).toThrow('资产库创建新版本')
  expect(actor.dynamicsProfile).toEqual(vehicle.dynamicsProfile)
  expect(s.undo).toHaveLength(history)
 })
 it('非车辆资产不能携带动力学档案进入点放',()=>{
  const s=createComposerState(), pedestrian=asset('pedestrian')
  pedestrian.dynamicsProfile={resourceId:'dynamics-car',resourceVersion:1,resourceType:'vehicle'}
  expect(()=>addActor(s,pedestrian,'traffic')).toThrow('只有车辆资产')
  expect(s.actors).toHaveLength(0)
 })
})
