import { describe, expect, it } from 'vitest'
import { addActor, alignActors, copyActors, createComposerState, removeActors, restoreDocument, snapshot, undo, redo, updateActor, validateComposer,
  bindActorAsset, beginLegacyMigration, finishMigration, setMigrationActor, setMigrationFields, resolveMigrationActor, executeCommand,
  editScene, moveActors, selectActors, setActorBehaviors, setActorRoute, setRoad, setSceneFields, installComposerDocument, installReadOnlySource,
  forkComposer, composerDraft, type SceneDraft, type MigrationDraft } from './sceneComposer'
import type { ActorAssetRecord } from './assetTypes'
import { buildScriptTemplate } from './sceneScriptTemplates'
import { normalizeSceneDocument } from './sceneDocument'
import { installScript, updateScript } from './sceneComposer'
import type { RoadPreviewData } from './roads'
export const asset=(kind:'vehicle'|'pedestrian'='vehicle',id='car'):ActorAssetRecord=>({schemaVersion:'aw-hil.actor-asset/1',assetId:id,version:1,kind,blueprintId:`${kind}.real`,name:kind==='vehicle'?'测试车辆':'测试行人',dimensions:{lengthM:4,widthM:2,heightM:1.5},collision:{shape:'box',dimensions:{lengthM:4,widthM:2,heightM:1.5},center:{x:0,y:0,z:0}},physics:[],license:{name:'已核验',reference:'fixture'},source:{fileName:'real.glb',sha256:'a'.repeat(64),origin:'fixture'},available:true,status:'active',frameDeclaration:{schemaVersion:'aw-hil.actor-frame/1',glbSha256:'a'.repeat(64),unit:'m',handedness:'right',glb:{forward:[1,0,0],left:[0,1,0],up:[0,0,1],origin:[0,0,0]},collision:{forward:[1,0,0],left:[0,1,0],up:[0,0,1],origin:[0,0,0]},source:{method:'manual-review',reference:'explicit contract-fixture axes'},engineVerified:false}})

describe('剧本精确资产、事件与撤销/重开回归', () => {
 const preview:RoadPreviewData={roads:[{id:'0',name:'fixture',junctionId:'-1',lengthM:150,centerline:[[0,0],[150,0]],lanes:[-1,-2].map(id=>({id,type:'driving',widthM:3.5,marking:'broken',centerline:[[0,id*3.5],[150,id*3.5]],leftEdge:[[0,id*3.5+1.75],[150,id*3.5+1.75]],rightEdge:[[0,id*3.5-1.75],[150,id*3.5-1.75]]}))},
 {id:'1',name:'cross-fixture',junctionId:'-1',lengthM:80,centerline:[[40,-40],[40,40]],lanes:[{id:-1,type:'driving',widthM:3.5,marking:'solid',centerline:[[42,-40],[42,40]],leftEdge:[[40,-40],[40,40]],rightEdge:[[44,-40],[44,40]]}]}],signals:[]}
 const choices={ego:asset(),vehicle:asset(),person:asset('pedestrian','person'),signal:{...asset(),assetId:'signal',kind:'traffic-light' as const,blueprintId:null}}
 it.each(['overtaking','red-light-stop','cut-in','pedestrian-crossing','custom'] as const)('%s从提供的道路与精确资产生成可完整保存的文档', template=>{
  const s=ready(), built=buildScriptTemplate(template,preview,choices,60), before=composerDraft(s)
  installScript(s,built.actors,built.assets,built.script)
  const saved=snapshot(s);expect(saved.script?.template).toBe(template);expect(saved.actors.every(a=>a.assetDigest==='a'.repeat(64))).toBe(true)
  expect(saved.actors.find(a=>a.role==='ego')!.behaviors).toEqual([])
  undo(s);expect(composerDraft(s)).toEqual(before);expect(s.script).toBeUndefined();redo(s);expect(snapshot(s)).toEqual(saved)
  const reopened=createComposerState();restoreDocument(reopened,JSON.parse(JSON.stringify(saved)));expect(snapshot(reopened)).toEqual(saved)
 })
 it('脚本编辑同步判定引用；悬空删除/依赖循环/主车控制整单拒绝',()=>{
  const s=ready(),built=buildScriptTemplate('red-light-stop',preview,choices,60);installScript(s,built.actors,built.assets,built.script)
  const original=snapshot(s), script=structuredClone(s.script!)
  script.events.find(e=>e.id==='red')!.trigger.value=19;script.events.find(e=>e.id==='cross-traffic')!.trigger.value=3
  script.evaluations.find(r=>r.id==='safe-gap')!.threshold=4;updateScript(s,script);const changed=snapshot(s)
  expect(changed.script!.events.find(e=>e.id==='red')!.trigger.value).toBe(19)
  undo(s);expect(snapshot(s)).toEqual(original);redo(s);expect(snapshot(s)).toEqual(changed)
  expect(()=>removeActors(s,['signal'])).toThrow('不存在');expect(snapshot(s)).toEqual(changed)
  const cycle=structuredClone(script);cycle.events.find(e=>e.id==='red')!.trigger={type:'after-event',eventId:'cross-traffic',value:0,comparison:'at-least'}
  expect(()=>updateScript(s,cycle)).toThrow('循环');expect(snapshot(s)).toEqual(changed)
  const ego=structuredClone(script);ego.events[0]!.actorId='ego';expect(()=>updateScript(s,ego)).toThrow('主车')
  const omitted=structuredClone(changed);delete omitted.actors[0]!.assetDigest;expect(()=>normalizeSceneDocument(omitted)).toThrow('摘要')
 })
 it('不存在双车道/横向车道或缺精确资产时不生成替代模板',()=>{
  const one=structuredClone(preview);one.roads[0]!.lanes.splice(1)
  expect(()=>buildScriptTemplate('overtaking',one,choices,60)).toThrow('相邻车道')
  one.roads.splice(1);expect(()=>buildScriptTemplate('red-light-stop',one,choices,60)).toThrow('横向车道')
  expect(()=>buildScriptTemplate('overtaking',preview,{ego:asset()},60)).toThrow('精确资产')
 })
})
describe('真实场景文档编排',()=>{
 it('拒绝无道路或无主车的文档',()=>{const s=createComposerState();expect(validateComposer(s)).toEqual(['未绑定道路','缺少主车']);expect(validateComposer(s)).toContain('未绑定道路')})
 it('100 个真实资产实例可复制、对齐、撤销且保留业务字段',()=>{const s=createComposerState();s.road={schemaVersion:'aw-hil.road-reference/1',source:'opendrive',fileSha256:'a'.repeat(64),sourceFileId:'a'.repeat(64),roadMu:.8,segments:[]};addActor(s,asset(),'ego');for(let i=0;i<99;i++)addActor(s,asset('pedestrian',`ped-${i}`),'traffic',{x:i,y:i,z:0});expect(s.actors).toHaveLength(100);s.selectedIds=s.actors.slice(1,4).map(a=>a.id);alignActors(s,'x');copyActors(s,s.selectedIds);expect(s.actors).toHaveLength(103);undo(s);expect(s.actors).toHaveLength(100)})
 it('主车不可删除，非法速度和航向有中文错误',()=>{const s=createComposerState();s.road={schemaVersion:'aw-hil.road-reference/1',source:'opendrive',fileSha256:'a'.repeat(64),sourceFileId:'a'.repeat(64),roadMu:.8,segments:[]};const a=addActor(s,asset(),'ego');expect(()=>removeActors(s,[a.id])).toThrow('主车');updateActor(s,a.id,{speedMps:4,pose:{x:0,y:0,z:0,yawDeg:200}});expect(validateComposer(s).join('')).toContain('航向无效')})
 it('主车复制与初始撤销不会生成非法双主车或抛异常',()=>{const s=createComposerState();const a=addActor(s,asset(),'ego');expect(()=>copyActors(s,[a.id])).toThrow('主车');undo(s);expect(s.actors).toHaveLength(0)})
 it('编排保存快照重开逐字段保持一致',()=>{const s=createComposerState();s.road={schemaVersion:'aw-hil.road-reference/1',source:'opendrive',fileSha256:'a'.repeat(64),sourceFileId:'a'.repeat(64),roadMu:.4,segments:[]};const a=addActor(s,asset(),'ego');updateActor(s,a.id,{pose:{x:10,y:20,z:.2,yawDeg:90},route:[{x:10,y:20,z:0},{x:20,y:30,z:0}],behaviors:[{action:'set-speed',speedMps:3,trigger:{type:'time',value:10,comparison:'at-least'}}]});const original=snapshot(s),reopened=createComposerState();restoreDocument(reopened,original);expect(snapshot(reopened)).toEqual(original)})
it('车辆动力学精确版本随资产进入文档并支持换绑撤销',()=>{const s=createComposerState();setRoad(s,{schemaVersion:'aw-hil.road-reference/1',source:'opendrive',fileSha256:'c'.repeat(64),sourceFileId:'c'.repeat(64),roadMu:.4,segments:[]});const profile={resourceId:'vehicle-profile',resourceVersion:3,resourceType:'vehicle' as const};const first={...asset(),dynamicsProfile:profile};const a=addActor(s,first,'ego');expect(s.actors[0]?.dynamicsProfile).toEqual(profile);const second={...asset('vehicle','second'),dynamicsProfile:{...profile,resourceVersion:4}};bindActorAsset(s,a.id,second);expect(s.actors[0]?.dynamicsProfile?.resourceVersion).toBe(4);undo(s);expect(s.actors[0]?.dynamicsProfile?.resourceVersion).toBe(3);expect(()=>updateActor(s,a.id,{dynamicsProfile:{...profile,resourceVersion:8}})).toThrow('显式换绑')})
})

function ready() {
 const state=createComposerState();setRoad(state,{schemaVersion:'aw-hil.road-reference/1',source:'opendrive',fileSha256:'c'.repeat(64),sourceFileId:'c'.repeat(64),roadMu:.4,segments:[]})
 addActor(state,asset(),'ego');return state
}
describe('命令、完整历史与只读边界',()=>{
 it.each(['copy','align','remove','move'] as const)('群组%s含陈旧对象ID时整单拒绝且保留历史与选择',operation=>{
  const s=ready(), first=addActor(s,asset('vehicle','traffic-a'),'traffic'), second=addActor(s,asset('vehicle','traffic-b'),'traffic')
  selectActors(s,[first.id,second.id]);const before=composerDraft(s), history=structuredClone(s.undo), selection=[...s.selectedIds]
  const ids=[first.id,'unresolved-or-stale',second.id]
  if(operation==='copy')expect(()=>copyActors(s,ids)).toThrow(/对象不存在|目标|解析/)
  else if(operation==='align')expect(()=>executeCommand(s,{type:'actors.align',ids,axis:'x'})).toThrow(/对象不存在|目标|解析/)
  else if(operation==='remove')expect(()=>removeActors(s,ids)).toThrow(/对象不存在|目标|解析/)
  else expect(()=>moveActors(s,ids.map(id=>({id,pose:{x:3,y:4,z:5,yawDeg:10}})))).toThrow(/对象不存在|目标|解析/)
  expect(composerDraft(s)).toEqual(before);expect(s.undo).toEqual(history);expect(s.selectedIds).toEqual(selection)
 })
 it('unknown锁住持久编辑和历史，但选择可查看；saving期间继续本地编辑仍允许',()=>{
  const s=ready(), other=addActor(s,asset('vehicle','traffic-a'),'traffic')
  updateActor(s,other.id,{name:'未决前编辑'});undo(s)
  const before=composerDraft(s), history=structuredClone({undo:s.undo,redo:s.redo})
  s.session.status='unknown'
  for(const action of [()=>updateActor(s,other.id,{name:'不应提交'}),()=>moveActors(s,[{id:other.id,pose:{x:8,y:9,z:0,yawDeg:0}}]),
   ()=>setActorRoute(s,other.id,[{x:1,y:2,z:0},{x:3,y:4,z:0}]),()=>setActorBehaviors(s,other.id,[]),
   ()=>copyActors(s,[other.id]),()=>alignActors(s,'x'),()=>removeActors(s,[other.id]),()=>undo(s),()=>redo(s),()=>forkComposer(s)])
   expect(action).toThrow(/未知|核对|未确认/)
  selectActors(s,[other.id]);expect(s.selectedIds).toEqual([other.id]);expect(composerDraft(s)).toEqual(before)
  expect({undo:s.undo,redo:s.redo}).toEqual(history);expect(s.session.status).toBe('unknown')
  s.session.status='saving';updateActor(s,other.id,{name:'保存请求之后的新编辑'})
  expect(s.actors.find(row=>row.id===other.id)!.name).toBe('保存请求之后的新编辑')
 })
 it('每种持久编辑命令均可撤销和重做，组合环境与道路只记一次',()=>{
  const s=ready(), a=addActor(s,asset('vehicle','second'),'traffic'), before=composerDraft(s), count=s.undo.length
  editScene(s,{fields:{name:'编辑后的名字',description:'',environment:{weather:'fog',timeOfDay:'evening',clockTime:'18:45',rain:.2,snow:0,fog:.8,roadState:'wet',lighting:'dusk'},durationS:120,provenance:{source:'unchanged-author',sourceSha256:'f'.repeat(64),tool:'审核工具',toolVersion:'2'}},road:{schemaVersion:'aw-hil.road-reference/1',source:'carla-map',mapName:'Town03',roadMu:.3,segments:[]}})
  const edited=composerDraft(s);expect(s.undo.length).toBe(count+1);undo(s);expect(composerDraft(s)).toEqual(before);redo(s);expect(composerDraft(s)).toEqual(edited)
  const pose={x:3,y:4,z:5,yawDeg:60};moveActors(s,[{id:a.id,pose},{id:s.actors[0]!.id,pose:{x:0,y:1,z:2,yawDeg:-90}}])
  expect(s.undo.length).toBe(count+2);undo(s);expect(composerDraft(s)).toEqual(edited);redo(s);expect(s.actors.find(row=>row.id===a.id)?.pose).toEqual(pose)
  const sequence=[()=>updateActor(s,a.id,{name:'新对象名',speedMps:2}),()=>setActorRoute(s,a.id,[{x:0,y:0,z:0},{x:2,y:2,z:0}]),()=>setActorBehaviors(s,a.id,[{action:'stop',trigger:{type:'time',value:1,comparison:'at-least'}}])]
  for(const command of sequence){const old=composerDraft(s);command();const changed=composerDraft(s);undo(s);expect(composerDraft(s)).toEqual(old);redo(s);expect(composerDraft(s)).toEqual(changed)}
 })
 it('来源和缺省/空描述在restore及undo中完整保真',()=>{
  const s=ready();setSceneFields(s,{description:'',provenance:{source:'imported',sourceSha256:'e'.repeat(64),tool:'original-tool',toolVersion:'8'}})
  const document=snapshot(s), restored=createComposerState();restoreDocument(restored,document);expect(snapshot(restored)).toEqual(document)
  setSceneFields(restored,{description:undefined});undo(restored);expect(snapshot(restored)).toEqual(document);redo(restored);expect(snapshot(restored).description).toBeUndefined()
 })
 it('缺frame、不可用资产及普通patch重绑均拒绝而不改状态',()=>{
  const s=ready(), before=composerDraft(s), missing=asset();delete missing.frameDeclaration
  expect(()=>addActor(s,missing,'traffic')).toThrow('坐标');expect(()=>addActor(s,{...asset(),available:false},'traffic')).toThrow('不可用')
  expect(()=>updateActor(s,s.actors[0]!.id,{assetId:'not-authorized'})).toThrow('显式换绑');expect(composerDraft(s)).toEqual(before)
  const next={...asset('vehicle','bound-v2'),version:2};bindActorAsset(s,s.actors[0]!.id,next);expect(s.actors[0]!.assetId).toBe('bound-v2');undo(s);expect(composerDraft(s)).toEqual(before)
 })
 it('换绑无动力学档案资产清除旧引用且撤销重做完整恢复',()=>{
  const s=ready(), profile={resourceId:'vehicle-profile',resourceVersion:3,resourceType:'vehicle' as const}
  const id=s.actors[0]!.id, withProfile={...asset('vehicle','with-profile'),dynamicsProfile:profile}
  bindActorAsset(s,id,withProfile);const before=composerDraft(s)
  bindActorAsset(s,id,asset('vehicle','without-profile'))
  const changed=composerDraft(s), changedActor=changed.actors.find(row=>row.id===id)!
  expect(changedActor.assetId).toBe('without-profile')
  expect(Object.prototype.hasOwnProperty.call(changedActor,'dynamicsProfile')).toBe(false)
  expect(Object.prototype.hasOwnProperty.call(snapshot(s).actors[0]!,'dynamicsProfile')).toBe(false)
  undo(s);expect(composerDraft(s)).toEqual(before);expect(s.actors[0]!.dynamicsProfile).toEqual(profile)
  redo(s);expect(composerDraft(s)).toEqual(changed);expect(Object.prototype.hasOwnProperty.call(s.actors[0]!,'dynamicsProfile')).toBe(false)
 })
 it('复制车辆动力学引用与输入及历史深隔离',()=>{
  const s=ready(), profile={resourceId:'vehicle-profile',resourceVersion:3,resourceType:'vehicle' as const}
  const source=addActor(s,{...asset('vehicle','profile-traffic'),dynamicsProfile:profile},'traffic')
  expect(source.dynamicsProfile).not.toBe(profile)
  profile.resourceVersion=99;expect(source.dynamicsProfile!.resourceVersion).toBe(3)
  copyActors(s,[source.id]);const copy=s.actors.find(row=>s.selectedIds.includes(row.id))!, original=s.actors.find(row=>row.id===source.id)!
  expect(copy.dynamicsProfile).toEqual(original.dynamicsProfile);expect(copy.dynamicsProfile).not.toBe(original.dynamicsProfile)
  // Mutating a test-held copy must not alter the source or immutable command history.
  copy.dynamicsProfile!.resourceVersion=42;expect(original.dynamicsProfile!.resourceVersion).toBe(3)
  undo(s);expect(s.actors.find(row=>row.id===source.id)!.dynamicsProfile!.resourceVersion).toBe(3)
  redo(s);expect(s.actors.find(row=>row.id===copy.id)!.dynamicsProfile!.resourceVersion).toBe(3)
 })
 it('平台明确placementReady=false时新增和换绑均拒绝，未携带旧可选字段仍兼容',()=>{
  const s=ready(), before=composerDraft(s), unavailable={...asset('vehicle','not-ready'),placementReady:false,frameError:'坐标证据已被平台锁定'}
  expect(()=>addActor(s,unavailable,'traffic')).toThrow('坐标证据已被平台锁定')
  expect(()=>bindActorAsset(s,s.actors[0]!.id,unavailable)).toThrow('坐标证据已被平台锁定')
  expect(composerDraft(s)).toEqual(before)
  addActor(s,asset('vehicle','legacy-optional'),'traffic');expect(s.actors).toHaveLength(2)
 })
 it('删除被引用对象先拒绝；复制选中对象重映射内部引用并保留外部引用',()=>{
  const s=ready(), a=addActor(s,asset('vehicle','a'),'traffic'), b=addActor(s,asset('vehicle','b'),'traffic'), ego=s.actors[0]!
  setActorBehaviors(s,a.id,[{action:'follow',targetId:b.id,trigger:{type:'distance',value:4,targetId:ego.id,comparison:'at-most'}}])
  const before=composerDraft(s);expect(()=>removeActors(s,[b.id])).toThrow('引用');expect(composerDraft(s)).toEqual(before)
  copyActors(s,[a.id,b.id]);const copies=s.actors.filter(row=>s.selectedIds.includes(row.id)), ca=copies.find(row=>row.assetId==='a')!,cb=copies.find(row=>row.assetId==='b')!
  expect(ca.behaviors[0]!.targetId).toBe(cb.id);expect(ca.behaviors[0]!.trigger.targetId).toBe(ego.id)
  removeActors(s,[ca.id,cb.id]);expect(s.actors).toHaveLength(3);undo(s);expect(s.actors).toHaveLength(5)
 })
 it('显式历史会话不可被restore或编辑解除，只能fork为新身份',()=>{
  const original=ready(), d=snapshot(original), s=createComposerState()
  installComposerDocument(s,d,{mode:'history',readOnly:true,status:'idle',scenarioId:'old-scene',versionId:'old-version',baseSha256:'a'.repeat(64),warnings:[],dirty:false})
  expect(()=>setSceneFields(s,{name:'偷偷覆盖'})).toThrow('只读');expect(()=>restoreDocument(s,d)).toThrow('只读');expect(()=>undo(s)).toThrow('只读')
  forkComposer(s);expect(s.session.mode).toBe('new');expect(s.session.scenarioId).toBeUndefined();expect(snapshot(s)).toEqual(d)
 })
 it('128条历史有界且丢弃最老事务明确标记，普通新命令清redo',()=>{
  const s=ready();for(let i=0;i<140;i++)setSceneFields(s,{name:'场景'+i})
  expect(s.undo).toHaveLength(128);expect(s.session.historyTruncated).toBe(true);undo(s);expect(s.redo).toHaveLength(1)
  setSceneFields(s,{name:'新分支'});expect(s.redo).toHaveLength(0)
 })
})

describe('旧档案逐项显式解析',()=>{
 function legacy() {
  const state=createComposerState(), original={kept:'original evidence'}, migration:MigrationDraft={name:'旧档案',sourceRoad:{mapName:'unknown'},provenance:{source:'legacy-snapshot',sourceSha256:'d'.repeat(64)},actors:[{id:'old-ego',name:'旧主车',role:'ego',kind:'vehicle',blueprintId:'vehicle.old',pose:{x:1,y:2,z:3,yawDeg:0},speedMps:0,route:[],behaviors:[],behaviorsResolved:false,legacyBehavior:'idle',legacyTrigger:null}]}
  installReadOnlySource(state,{mode:'legacy',readOnly:true,status:'idle',scenarioId:'legacy-source',warnings:['请逐项核对'],originalSnapshot:original,migrationDraft:migration,dirty:false});return state
 }
 it('旧副本未解析资产/时长/道路不能保存，不伪填默认值且原档案不动',()=>{
  const s=legacy(), original=s.session.originalSnapshot;expect(()=>snapshot(s)).toThrow('未解析');expect(()=>forkComposer(s)).toThrow('缺少完整')
  beginLegacyMigration(s);expect(s.session.scenarioId).toBeUndefined();expect(Number.isNaN(s.durationS)).toBe(true);expect(s.actors).toHaveLength(0)
  selectActors(s,['old-ego']);expect(s.selectedIds).toEqual(['old-ego']);expect(()=>finishMigration(s)).toThrow('环境、道路与时长')
  resolveMigrationActor(s,'old-ego',asset());expect(s.actors).toHaveLength(1);undo(s);expect(s.actors).toHaveLength(0);redo(s);expect(s.actors).toHaveLength(1)
  setMigrationFields(s,{environment:{weather:'cloudy'},durationS:50,road:{schemaVersion:'aw-hil.road-reference/1',source:'carla-map',mapName:'Town01',roadMu:.5,segments:[]}})
  expect(()=>finishMigration(s)).toThrow('复核');setMigrationActor(s,'old-ego',{behaviorsResolved:true});finishMigration(s)
  expect(s.session.mode).toBe('new');expect(snapshot(s).durationS).toBe(50);expect(original).toEqual({kept:'original evidence'});expect(snapshot(s).provenance.sourceSha256).toBe('d'.repeat(64))
 })
 it('解析副本移动与行为修改进入历史，未知原生档案不自动转换',()=>{
  const s=legacy();beginLegacyMigration(s);resolveMigrationActor(s,'old-ego',asset());const before=s.session.migrationDraft!.actors[0]!.pose
  moveActors(s,[{id:'old-ego',pose:{x:10,y:20,z:30,yawDeg:40}}]);undo(s);expect(s.session.migrationDraft!.actors[0]!.pose).toEqual(before)
  const native=createComposerState();installReadOnlySource(native,{mode:'native',readOnly:true,status:'idle',warnings:[],originalSnapshot:{native:true},dirty:false})
  expect(()=>beginLegacyMigration(native)).toThrow('原生');expect(()=>forkComposer(native)).toThrow('缺少完整')
 })
 it('旧场景显式解析保留审核资产动力学精确引用，清除与历史可逆且不改原档案',()=>{
  const s=legacy(), original=s.session.originalSnapshot, profile={resourceId:'vehicle-profile',resourceVersion:7,resourceType:'vehicle' as const}
  beginLegacyMigration(s);resolveMigrationActor(s,'old-ego',{...asset('vehicle','profiled-asset'),dynamicsProfile:profile})
  expect(s.session.migrationDraft!.actors[0]!.dynamicsProfile).toEqual(profile)
  expect(s.actors[0]!.dynamicsProfile).toEqual(profile)
  profile.resourceVersion=99;expect(s.actors[0]!.dynamicsProfile!.resourceVersion).toBe(7)
  const withProfile=composerDraft(s)
  resolveMigrationActor(s,'old-ego',asset('vehicle','unprofiled-asset'))
  expect(Object.prototype.hasOwnProperty.call(s.session.migrationDraft!.actors[0]!,'dynamicsProfile')).toBe(false)
  expect(Object.prototype.hasOwnProperty.call(s.actors[0]!,'dynamicsProfile')).toBe(false)
  undo(s);expect(composerDraft(s)).toEqual(withProfile);expect(s.session.migrationDraft!.actors[0]!.dynamicsProfile!.resourceVersion).toBe(7)
  redo(s);expect(Object.prototype.hasOwnProperty.call(s.actors[0]!,'dynamicsProfile')).toBe(false)
  undo(s)
  setMigrationFields(s,{environment:{weather:'clear'},durationS:50,road:{schemaVersion:'aw-hil.road-reference/1',source:'carla-map',mapName:'Town01',roadMu:.5,segments:[]}})
  setMigrationActor(s,'old-ego',{behaviorsResolved:true});finishMigration(s)
  expect(snapshot(s).actors[0]!.dynamicsProfile).toEqual({resourceId:'vehicle-profile',resourceVersion:7,resourceType:'vehicle'})
  expect(original).toEqual({kept:'original evidence'});expect(s.session.scenarioId).toBeUndefined()
 })
})
