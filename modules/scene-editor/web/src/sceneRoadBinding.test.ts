import { afterEach,describe,expect,it,vi } from 'vitest'
import {deriveRoadFriction,listSavedRoads,loadSavedRoad} from './sceneRoadBinding'
import type {RoadReference} from './roads'
const sha='a'.repeat(64),newSha='b'.repeat(64)
const road:RoadReference={schemaVersion:'aw-hil.road-reference/1',source:'opendrive',fileSha256:sha,sourceFileId:sha,roadMu:.35,segments:[]}
const line:[[number,number],[number,number]]=[[0,0],[20,0]]
function payload(reference=road){return{code:0,data:{contract:'aw-hil.road-authoring/1',engineVerified:false,storageVerified:true,
  road:reference,validation:{passed:true,sha256:reference.fileSha256},preview:{roads:[{id:'0',name:'真实文件夹具',junctionId:'-1',lengthM:20,centerline:structuredClone(line),lanes:[{id:-1,type:'driving',widthM:3.5,marking:'solid',centerline:[[0,-1.75],[20,-1.75]],leftEdge:structuredClone(line),rightEdge:[[0,-3.5],[20,-3.5]]}]}],signals:[]}}}}
afterEach(()=>vi.unstubAllGlobals())
describe('authoritative surface binding',()=>{
  it('reads actual material μ and exact original identity without adding defaults',async()=>{
    vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify(payload()),{headers:{'content-type':'application/json'}})))
    const bound=await loadSavedRoad(sha)
    expect(bound.road.roadMu).toBe(.35);expect(bound.road.segments).toEqual([]);expect(bound.preview.roads[0].lanes).toHaveLength(1)
  })
  it('lists the only platform source catalog and rejects an unbound returned road',async()=>{
    vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify({code:0,data:{contract:'aw-hil.road-authoring/1',engineVerified:false,roads:[{sha256:sha,name:'道路.xodr',bytes:100}]}}),{headers:{'content-type':'application/json'}})))
    expect((await listSavedRoads())[0].sha256).toBe(sha)
    vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify(payload({...road,fileSha256:newSha,sourceFileId:newSha})),{headers:{'content-type':'application/json'}})))
    await expect(loadSavedRoad(sha)).rejects.toThrow('选择原件不一致')
  })
  it('submits whole prior reference and accepts only a durable new material original',async()=>{
    const next={...road,fileSha256:newSha,sourceFileId:newSha,roadMu:.5}
    const fetcher=vi.fn(async(_url:unknown,init:RequestInit|undefined)=>{
      expect(JSON.parse(String(init?.body))).toEqual({road,roadMu:.5,segments:[]})
      return new Response(JSON.stringify(payload(next)),{headers:{'content-type':'application/json'}})
    });vi.stubGlobal('fetch',fetcher)
    expect((await deriveRoadFriction(road,.5,[])).road.fileSha256).toBe(newSha);expect(fetcher).toHaveBeenCalledTimes(1)
  })
  it('keeps lost writes unknown and never retries',async()=>{
    const fetcher=vi.fn(async()=>{throw new Error('response lost')});vi.stubGlobal('fetch',fetcher)
    await expect(deriveRoadFriction(road,.5,[])).rejects.toMatchObject({outcomeUnknown:true});expect(fetcher).toHaveBeenCalledTimes(1)
  })
  it('rejects false engine claims, unconfirmed persistence and malformed geometry',async()=>{
    for(const modify of [(p:ReturnType<typeof payload>)=>p.data.engineVerified=true,(p:ReturnType<typeof payload>)=>p.data.storageVerified=false,
      (p:ReturnType<typeof payload>)=>p.data.preview.roads[0].lanes[0].leftEdge[0][0]=Number.NaN]){
      const value=payload();modify(value);vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify(value),{headers:{'content-type':'application/json'}})))
      await expect(loadSavedRoad(sha)).rejects.toThrow()
    }
  })
  it('rejects mismatched centerline and edge samples before publishing geometry',async()=>{
    const value=payload();value.data.preview.roads[0].lanes[0].centerline.push([30,-1.75])
    vi.stubGlobal('fetch',vi.fn(async()=>new Response(JSON.stringify(value),{headers:{'content-type':'application/json'}})))
    await expect(loadSavedRoad(sha)).rejects.toThrow('中心线与边线数量不一致')
  })
})
