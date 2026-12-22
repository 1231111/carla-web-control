import { describe,expect,it } from 'vitest'
import {validateFrameDeclaration} from './assetTypes'
const digest='a'.repeat(64)
const declaration=()=>({schemaVersion:'aw-hil.actor-frame/1',glbSha256:digest,unit:'m',handedness:'right',
  glb:{forward:[0,0,1],left:[1,0,0],up:[0,1,0],origin:[1,2,3]},
  collision:{forward:[0,-1,0],left:[1,0,0],up:[0,0,1],origin:[4,5,6]},
  source:{method:'manual-review',reference:'经原件坐标与碰撞制作记录核对，未作CARLA验证'},engineVerified:false})
describe('asset frame wire validation',()=>{
  it('keeps distinct GLB and collision axes and nonzero pivots without centering',()=>{
    const input=declaration(),frame=validateFrameDeclaration(input,digest)
    expect(frame).toEqual(input);frame.glb.origin[0]=9;expect(input.glb.origin[0]).toBe(1)
  })
  it('rejects hashes, handedness, missing declarations, parallel axes and fake engine claims',()=>{
    const changes=[(f:ReturnType<typeof declaration>)=>f.glbSha256='0'.repeat(64),
      (f:ReturnType<typeof declaration>)=>f.handedness='left',
      (f:ReturnType<typeof declaration>)=>f.glb.left=[-1,0,0],
      (f:ReturnType<typeof declaration>)=>f.glb.up=[0,0,1],
      (f:ReturnType<typeof declaration>)=>f.glb.origin=[NaN,0,0],
      (f:ReturnType<typeof declaration>)=>f.source.reference='',
      (f:ReturnType<typeof declaration>)=>f.engineVerified=true]
    for(const change of changes){const input=declaration();change(input);expect(()=>validateFrameDeclaration(input,digest)).toThrow()}
    expect(()=>validateFrameDeclaration(undefined,digest)).toThrow('缺少')
  })
})
