import { AssetFailure } from './assetTypes'
import type { SceneRoadReference } from './sceneComposer'
import type { RoadPreviewData, XY } from './roads'
import { normalizeRoad } from './sceneDocument'

export interface SavedRoadSummary { sha256:string;name:string;bytes:number;createdAt?:string;source?:string }
export interface BoundSceneRoad { road:SceneRoadReference;preview:RoadPreviewData }
const BASE='/api/v1/scene-editor/roads', SHA=/^[0-9a-f]{64}$/
function object(value:unknown):value is Record<string,unknown>{return value!==null&&typeof value==='object'&&!Array.isArray(value)}
async function request(path:string,signal?:AbortSignal,body?:unknown){
  const timeout=AbortSignal.timeout(20_000),combined=signal?AbortSignal.any([signal,timeout]):timeout
  const writing=body!==undefined
  try{
    const response=await fetch(BASE+path,{credentials:'same-origin',signal:combined,headers:body===undefined?{}:{'content-type':'application/json'},
      ...(writing?{method:'POST',body:JSON.stringify(body)}:{})})
    if(response.headers.get('content-type')?.split(';')[0]!=='application/json')throw new AssetFailure('道路回执类型无效',writing)
    if(!response.body)throw new AssetFailure('道路回执为空',writing)
    const reader=response.body.getReader(),chunks:Uint8Array[]= [];let length=0
    try{while(true){combined.throwIfAborted();const part=await reader.read();if(part.done)break;length+=part.value.length;if(length>12*1024*1024)throw new AssetFailure('道路回执超过12MiB',writing);chunks.push(part.value)}}
    catch(error){await reader.cancel().catch(()=>{});throw error}finally{reader.releaseLock()}
    const bytes=new Uint8Array(length);let offset=0;for(const chunk of chunks){bytes.set(chunk,offset);offset+=chunk.length}
    const envelope:unknown=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes))
    if(!object(envelope))throw new AssetFailure('道路回执无效',writing)
    if(!response.ok||envelope.code!==0)throw new AssetFailure(typeof envelope.message==='string'?envelope.message:'道路请求失败',envelope.outcomeUnknown===true,response.status)
    if(!object(envelope.data)||envelope.data.contract!=='aw-hil.road-authoring/1'||envelope.data.engineVerified!==false)throw new AssetFailure('道路契约或真实性标识未确认',writing)
    return envelope.data
  }catch(error){
    if(error instanceof AssetFailure)throw error
    if(writing)throw new AssetFailure('材料派生结果未知，请刷新主平台原件后核对，禁止自动重发',true)
    throw new AssetFailure('道路目录或原件读取失败，未确认绑定')
  }
}
function bound(value:Record<string,unknown>):BoundSceneRoad{
  const road=value.road,preview=value.preview
  if(!object(road)||road.schemaVersion!=='aw-hil.road-reference/1'||road.source!=='opendrive'||typeof road.fileSha256!=='string'||!SHA.test(road.fileSha256)||road.sourceFileId!==road.fileSha256||typeof road.roadMu!=='number'||road.roadMu<.1||road.roadMu>.9||!Array.isArray(road.segments)||!object(preview)||!Array.isArray(preview.roads)||preview.roads.length===0||!Array.isArray(preview.signals)||value.storageVerified!==true||!object(value.validation)||value.validation.passed!==true||value.validation.sha256!==road.fileSha256)throw new AssetFailure('道路完整引用、几何预览或落盘回执不符')
  const checkedPreview=validatePreview(preview)
  // Wire/domain fields are checked again by /documents/validate before saving.
  return {road:normalizeRoad(road),preview:checkedPreview}
}
function validatePreview(value:Record<string,unknown>):RoadPreviewData{
  if(!Array.isArray(value.roads)||!Array.isArray(value.signals))throw new AssetFailure('道路预览结构无效')
  let pointCount=0
  function points(value:unknown):XY[]{
    if(!Array.isArray(value)||value.length<2)throw new AssetFailure('道路预览边线不完整')
    return value.map((p:unknown)=>{if(!Array.isArray(p)||p.length!==2||!p.every(n=>typeof n==='number'&&Number.isFinite(n)&&Math.abs(n)<=1_000_000)||++pointCount>1_000_000)throw new AssetFailure('道路预览点无效或超限');return[p[0],p[1]] as XY})
  }
  const roads=value.roads.map((row:unknown)=>{
    if(!object(row)||typeof row.id!=='string'||typeof row.name!=='string'||typeof row.junctionId!=='string'||!Array.isArray(row.lanes)||typeof row.lengthM!=='number'||!Number.isFinite(row.lengthM)||row.lengthM<=0)throw new AssetFailure('道路预览条目无效')
    const lanes=row.lanes.map((lane:unknown)=>{
      if(!object(lane)||typeof lane.id!=='number'||!Number.isInteger(lane.id)||typeof lane.type!=='string'||typeof lane.marking!=='string'||typeof lane.widthM!=='number'||!Number.isFinite(lane.widthM)||lane.widthM<=0)throw new AssetFailure('道路预览车道无效')
      const leftEdge=points(lane.leftEdge),rightEdge=points(lane.rightEdge),centerline=points(lane.centerline)
      if(leftEdge.length!==rightEdge.length||centerline.length!==leftEdge.length)throw new AssetFailure('道路预览中心线与边线数量不一致')
      return {id:lane.id,type:lane.type,marking:lane.marking,widthM:lane.widthM,centerline,leftEdge,rightEdge}
    })
    return {id:row.id,name:row.name,junctionId:row.junctionId,lengthM:row.lengthM,centerline:points(row.centerline),lanes}
  })
  const signals=value.signals.map((row:unknown)=>{
    if(!object(row)||!['x','y','z','yawDeg'].every(key=>typeof row[key]==='number'&&Number.isFinite(row[key])&&Math.abs(row[key] as number)<=1_000_000))throw new AssetFailure('道路信号位置无效')
    return {x:row.x as number,y:row.y as number,z:row.z as number,yawDeg:row.yawDeg as number}
  })
  return {roads,signals}
}
export async function listSavedRoads(signal?:AbortSignal):Promise<SavedRoadSummary[]>{
  const data=await request('/library',signal)
  if(!Array.isArray(data.roads))throw new AssetFailure('主平台道路列表无效')
  return data.roads.map((row:unknown)=>{if(!object(row)||typeof row.sha256!=='string'||!SHA.test(row.sha256)||typeof row.name!=='string'||!row.name.trim()||!Number.isInteger(row.bytes)||typeof row.bytes!=='number'||row.bytes<=0||row.bytes>2*1024*1024)throw new AssetFailure('道路目录条目身份或大小无效');return{sha256:row.sha256,name:row.name,bytes:row.bytes,...(typeof row.source==='string'?{source:row.source}:{})}})
}
export async function loadSavedRoad(sha:string,signal?:AbortSignal):Promise<BoundSceneRoad>{
  if(!SHA.test(sha))throw new AssetFailure('道路摘要无效')
  const result=bound(await request('/bound/'+sha,signal))
  if(result.road.fileSha256!==sha)throw new AssetFailure('道路绑定与选择原件不一致')
  return result
}
export async function deriveRoadFriction(road:SceneRoadReference,roadMu:number,segments:SceneRoadReference['segments'],signal?:AbortSignal):Promise<BoundSceneRoad>{
  if(road.source!=='opendrive')throw new AssetFailure('内置地图没有可派生的道路材料原件')
  const result=bound(await request('/derive-friction',signal,{road,roadMu,segments}))
  if(result.road.roadMu!==roadMu)throw new AssetFailure('材料派生读回与目标摩擦不一致',true)
  const lengths=new Map(result.preview.roads.map(row=>[row.id,row.lengthM]))
  if(segments.some(s=>!lengths.has(s.roadId)||s.endM>lengths.get(s.roadId)!)||result.road.segments.some(s=>!lengths.has(s.roadId)||s.endM>lengths.get(s.roadId)!))throw new AssetFailure('材料派生包含无效道路或分段范围',true)
  for(const [id,length] of lengths){
    const target=segments.filter(s=>s.roadId===id),actual=result.road.segments.filter(s=>s.roadId===id)
    const boundaries=[...new Set([0,length,...target.flatMap(s=>[s.startM,s.endM]),...actual.flatMap(s=>[s.startM,s.endM])])].sort((a,b)=>a-b)
    const mu=(rows:SceneRoadReference['segments'],at:number)=>rows.find(s=>s.startM<=at&&at<s.endM)?.roadMu??roadMu
    for(let index=0;index<boundaries.length-1;index++)if(mu(target,(boundaries[index]+boundaries[index+1])/2)!==mu(actual,(boundaries[index]+boundaries[index+1])/2))throw new AssetFailure('材料派生读回与目标区间摩擦不一致',true)
  }
  return result
}
