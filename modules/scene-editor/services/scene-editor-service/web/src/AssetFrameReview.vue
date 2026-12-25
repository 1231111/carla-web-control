<script setup lang="ts">
import { computed,onBeforeUnmount,onMounted,reactive,ref,watch } from 'vue'
import { AssetFailure,assetDocument,getAssetVersion,loadAssetBytes,saveAssetDocument,validateFrameDeclaration,type ActorAssetDocument,type ActorAssetRecord,type AssetFrameBasis,type AssetFrameDeclaration,type FrameVector } from './assetTypes'
import { authoringWriteState,beginAuthoringCheck,beginAuthoringWrite,finishAuthoringCheck,finishAuthoringWrite,interruptAuthoringWrite,operationState,sameAuthoringValue,type AuthoringOperation } from './authoringWriteState'
const props=defineProps<{asset:ActorAssetRecord}>(),emit=defineEmits<{close:[];saved:[ActorAssetRecord];'operation-state':[AuthoringOperation]}>()
const axes:{value:string;name:string;vector:FrameVector}[]=[{value:'+X',name:'正 X',vector:[1,0,0]},{value:'-X',name:'负 X',vector:[-1,0,0]},{value:'+Y',name:'正 Y',vector:[0,1,0]},{value:'-Y',name:'负 Y',vector:[0,-1,0]},{value:'+Z',name:'正 Z',vector:[0,0,1]},{value:'-Z',name:'负 Z',vector:[0,0,-1]}]
const frames=ref([{label:'GLB 模型坐标',forward:'',up:'',origin:['','','']},{label:'碰撞声明坐标',forward:'',up:'',origin:['','','']}])
const reference=ref(''),evidenceSha=ref(''),acknowledged=ref(false),error=ref(''),exitWarning=ref(false),abort=new AbortController()
interface WriteTarget { document:ActorAssetDocument; declaration:AssetFrameDeclaration }
const transaction=computed(()=>reactive(authoringWriteState<WriteTarget>('asset-frame:'+props.asset.assetId)))
const busy=computed(()=>operationState(transaction.value).pending),unknown=computed(()=>operationState(transaction.value).unknown)
let closed=false
watch(()=>operationState(transaction.value),value=>emit('operation-state',value),{immediate:true,flush:'sync'})
const dialogHost=ref<HTMLElement>(),previousFocus=typeof document==='undefined'?null:document.activeElement
const readOnly=computed(()=>props.asset.productionBundle!==undefined||props.asset.frameDeclaration?.source.method==='blender-profile')
function basis(index:number):AssetFrameBasis{
  const input=frames.value[index],forward=axes.find(a=>a.value===input.forward)?.vector,up=axes.find(a=>a.value===input.up)?.vector
  if(!forward||!up||input.origin.some(v=>!String(v).trim()))throw new Error('请按模型制作依据明确前向、上向和原点，不能留空或猜测')
  const left:FrameVector=[up[1]*forward[2]-up[2]*forward[1],up[2]*forward[0]-up[0]*forward[2],up[0]*forward[1]-up[1]*forward[0]]
  return {forward:[...forward],up:[...up],left,origin:input.origin.map(Number) as FrameVector}
}
async function save(){
  if(busy.value||unknown.value||transaction.value.phase==='blocked'||readOnly.value)return
  error.value=''
  const state=transaction.value;let generation:number|undefined
  try{
    if(!acknowledged.value)throw new Error('请确认这是人工坐标审核，尚未经引擎验证')
    const declaration:AssetFrameDeclaration=validateFrameDeclaration({schemaVersion:'aw-hil.actor-frame/1',glbSha256:props.asset.source.sha256,
      unit:'m',handedness:'right',glb:basis(0),collision:basis(1),source:{method:'manual-review',reference:reference.value,...(evidenceSha.value?{evidenceSha256:evidenceSha.value}:{})},engineVerified:false},props.asset.source.sha256)
    const document=assetDocument(props.asset);document.version=props.asset.version+1
    generation=beginAuthoringWrite(state,{document,declaration})
    const row=await saveAssetDocument(document,null,props.asset.version,abort.signal,undefined,declaration)
    if(finishAuthoringWrite(state,generation,'confirmed')&&!closed)emit('saved',row)
  }catch(e){const message=e instanceof Error?e.message:'坐标审核未确认，请核对主平台';if(generation!==undefined)finishAuthoringWrite(state,generation,e instanceof AssetFailure&&!e.outcomeUnknown?'rejected':'unknown',message);if(!closed)error.value=message}
}
async function reconcile(){
  const state=transaction.value;if(state.phase!=='unknown')return
  const target=state.target!,generation=beginAuthoringCheck(state)
  try{
    const row=await getAssetVersion(target.document.assetId,target.document.version,abort.signal)
    const frame=row.frameDeclaration?Object.fromEntries(Object.entries(row.frameDeclaration).filter(([key])=>key!=='recordedBy'&&key!=='recordedAt')):undefined
    if(!sameAuthoringValue(assetDocument(row),target.document)||!sameAuthoringValue(frame,target.declaration))throw new Error('资产精确版本或坐标与原提交目标不一致')
    await loadAssetBytes(row,abort.signal)
    if(finishAuthoringCheck(state,generation,true,'精确版本、坐标及原件独立读回一致')&&!closed)emit('saved',row)
  }catch(e){finishAuthoringCheck(state,generation,false,(e instanceof Error?e.message:'核对未完成')+'；未找到不表示未执行，未知锁继续保留')}
}
function close(){if(busy.value)return;if(unknown.value)exitWarning.value=true;else emit('close')}
function keys(event:KeyboardEvent){
  if(event.key==='Escape'&&!busy.value){event.preventDefault();close()}
  if(event.key!=='Tab'||!dialogHost.value)return
  const controls=[...dialogHost.value.querySelectorAll<HTMLElement>('button,input,select,textarea')].filter(node=>!node.matches(':disabled')&&node.getClientRects().length)
  if(!controls.length)return
  const first=controls[0],last=controls[controls.length-1]
  if(event.shiftKey&&(document.activeElement===first||document.activeElement===dialogHost.value)){event.preventDefault();last.focus()}
  else if(!event.shiftKey&&(document.activeElement===last||document.activeElement===dialogHost.value)){event.preventDefault();first.focus()}
}
onMounted(()=>dialogHost.value?.focus())
onBeforeUnmount(()=>{closed=true;interruptAuthoringWrite(transaction.value);abort.abort();if(typeof HTMLElement!=='undefined'&&previousFocus instanceof HTMLElement&&previousFocus.isConnected)previousFocus.focus()})
</script>
<template><div class="frame-scrim"><section ref="dialogHost" class="frame-dialog" tabindex="-1" @keydown="keys" role="dialog" aria-modal="true" aria-labelledby="frame-title"><header><h2 id="frame-title">模型坐标审核</h2><button @click="close" :disabled="busy" aria-label="关闭坐标审核">×</button></header><p>{{asset.name}} · 当前第 {{asset.version}} 版</p><p class="hint">依据建模工具中的坐标轴填写；没有依据请先在 Blender 核对。审核将登记新版本，保留原件、碰撞尺寸和旧历史，不修改真实引擎。</p><div v-if="readOnly" class="hint">此资产已绑定 Blender 制作包，坐标由包内审核证据决定。需要变更时重新制作并登记，不可人工覆盖。</div><template v-else><fieldset :disabled="busy||unknown||transaction.phase==='blocked'" v-for="(frame,index) in frames" :key="index"><legend>{{frame.label}}</legend><label>前向<select v-model="frame.forward"><option value="">请明确选择</option><option v-for="axis in axes" :key="axis.value" :value="axis.value">{{axis.name}}</option></select></label><label>上向<select v-model="frame.up"><option value="">请明确选择</option><option v-for="axis in axes" :key="axis.value" :value="axis.value">{{axis.name}}</option></select></label><label class="origin">原点（米）<input v-for="(_,component) in frame.origin" :key="component" v-model="frame.origin[component]" type="number" :aria-label="`${frame.label}原点${['X','Y','Z'][component]}`" :placeholder="['X','Y','Z'][component]"/></label></fieldset><label>审核依据<textarea :disabled="busy||unknown||transaction.phase==='blocked'" v-model="reference" maxlength="4096" placeholder="模型坐标图、制作工程或审核记录；不能只凭外观猜朝向"/></label><label>证据摘要（可选）<input :disabled="busy||unknown||transaction.phase==='blocked'" v-model="evidenceSha" maxlength="64"/></label><label class="ack"><input type="checkbox" :disabled="busy||unknown||transaction.phase==='blocked'" v-model="acknowledged"/>已根据原件核对两套坐标；此声明尚未做 CARLA 回读验证</label></template><p v-if="transaction.phase==='blocked'" role="alert" class="error">{{transaction.detail}}</p><section v-if="unknown" class="hint"><b>结果未知 · 提交目标已保留</b><p>{{transaction.detail}}</p><textarea aria-label="坐标审核未决提交目标" readonly :value="JSON.stringify(transaction.target,null,2)"/><button @click="reconcile" :disabled="busy">只读核对坐标精确版本</button></section><section v-if="exitWarning" role="alert" class="hint"><p>退出不会确认执行结果，重新打开仍保留未知锁。</p><button @click="exitWarning=false">继续核对</button><button @click="emit('close')">确认退出并保留未决记录</button></section><p v-if="error" role="alert" class="error">{{error}}</p><footer><button @click="close" :disabled="busy">关闭</button><button v-if="!readOnly" @click="save" :disabled="busy||unknown||transaction.phase==='blocked'">{{busy?'保存并读回中…':'登记坐标新版本并读回'}}</button></footer></section></div></template>
<style scoped>.frame-scrim{position:fixed;inset:0;z-index:60;background:#07111dbb;display:grid;place-items:center}.frame-dialog{width:680px;max-width:calc(100vw - 32px);max-height:calc(100vh - 48px);overflow:auto;background:#10212def;color:#e6f1f6;padding:22px;border-radius:12px;backdrop-filter:blur(16px)}header,footer{display:flex;align-items:center;justify-content:space-between}h2{font-size:18px;margin:0}p,.hint,label,legend{font-size:12px;line-height:1.8}.hint{color:#b6c9d2}fieldset{border:0;border-top:1px dashed #385360;padding:14px 0;display:flex;gap:14px;flex-wrap:wrap}label{display:flex;gap:8px;align-items:center;margin:8px 0}input,select,textarea,button{background:#213c4e;color:#e6f1f6;border:1px solid #385360;border-radius:5px;padding:7px}textarea{flex:1;min-height:60px}.origin input{width:60px}.ack{color:#e4b789}.error{color:#ffc5b8}footer{justify-content:flex-end;gap:12px;border-top:1px dashed #385360;padding-top:14px}button{cursor:pointer}button:disabled{opacity:.5}</style>
