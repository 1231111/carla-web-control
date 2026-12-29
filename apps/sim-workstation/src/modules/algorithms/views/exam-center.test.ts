import { afterEach, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import ExamCenterView from './ExamCenterView.vue'
import ExamArchiveReplay from '../../simulation/components/ExamArchiveReplay.vue'
import { examApi, type ExamArchiveManifest, type ExamArchivePage } from '../api/exam'
import { checkedSelection, cloudConstraints, cloudVehicleRoutes, examVerdictSummary, taskSafetySummary, makeObservationFault, checkedEventGraceFrames, makeRegistration, makePerceptionRegion, officialDocument, officialFourDocument, officialSceneFileLimit, parseOfficialDocument, checkedNativeExamCatalog, type NativeExamSource, type NativeExamAssetCatalog, type ExamObservationFault } from '../models/exam'
vi.mock('../api/exam', () => ({ examApi: { compare: vi.fn(), scenarioPreflight: vi.fn(), shadow: vi.fn(), shadowAction: vi.fn(), nativeSource: vi.fn(), nativeAssets: vi.fn(), officialScenes: vi.fn(), officialScene: vi.fn(), publishOfficial: vi.fn(), catalog: vi.fn(), metrics: vi.fn(), algorithms: vi.fn(), tasks: vi.fn(), scenarios: vi.fn(), versions: vi.fn(), register: vi.fn(), check: vi.fn(), freeze: vi.fn(), start: vi.fn(), run: vi.fn(), stop: vi.fn(), evidence: vi.fn(), archiveManifest: vi.fn(), archivePage: vi.fn() } }))
const nativeWeatherFixture = { precipitation: 0, fog_density: 2, sun_altitude_angle: 30, sun_azimuth_angle: 320, wetness: 0, cloudiness: 10, wind_intensity: 5 }
// Synthetic server projection shape for software tests; it is not qualification evidence.
function catalogForSource(source: NativeExamSource): NativeExamAssetCatalog {
  return { contractVersion: 'aw-hil.native-asset-catalog/1', sourceSha256: 'e'.repeat(64), source, productionAccepted: false,
    assets: source.blueprints.filter(row => row.id.startsWith('vehicle.')).map((blueprint, index) => {
      const digest = (index + 1).toString(16).padStart(64, '0')
      return { assetId: 'carla-native-' + digest, assetVersion: 1 as const, assetDigest: digest, blueprintId: blueprint.id, name: '软件规范车辆', kind: 'vehicle' as const, sourceKind: 'blueprint' as const }
    }) }
}

it('freezes four explicit per-vehicle routes without filling missing coordinates or sharing references', () => {
  const rows = ['VUT1','VUT2','VUT3','VUT4'].map((vehicleId,index) => ({ vehicleId, waypoints: [{x:index,y:0,z:0},{x:index,y:20,z:0}] }))
  const value = cloudVehicleRoutes(rows)
  expect(value.contractVersion).toBe('aw-hil.cloud-vehicle-routes/1')
  rows[0]!.waypoints[1]!.y = 99
  expect(value.routes[0]!.waypoints[1]!.y).toBe(20)
  expect(() => cloudVehicleRoutes(rows.slice(0,3))).toThrow('四辆')
  expect(() => cloudVehicleRoutes(rows.map(row => ({ ...row, waypoints: [{x:'',y:'',z:''},{x:0,y:20,z:0}] })))).toThrow('不自动猜路线')
})
const catalog = [
  { inputId: 'camera_image', name: '相机', type: 'binary', unit: 'pixel', coordinate: 'sensor', frequencyHz: 20, format: 'bgra8', applicableTypes: ['perception', 'end_to_end'], isGroundTruth: false },
  { inputId: 'gt_objects', name: '目标真值', type: 'ground-truth', unit: 'm', coordinate: 'world', frequencyHz: 20, format: 'gt/1', applicableTypes: [], isGroundTruth: true },
]
async function page(options: { realReplay?: boolean } = {}) {
  vi.mocked(examApi.catalog).mockResolvedValue({ inputs: catalog })
  vi.mocked(examApi.metrics).mockResolvedValue({ metrics: {} })
  vi.mocked(examApi.algorithms).mockResolvedValue({ algorithms: [] })
  vi.mocked(examApi.tasks).mockResolvedValue({ tasks: [] })
  vi.mocked(examApi.scenarios).mockResolvedValue({ scenarios: [] })
  vi.mocked(examApi.officialScenes).mockResolvedValue({ scenarios: [] })
  vi.mocked(examApi.scenarioPreflight).mockImplementation(async (id, version) => ({ contractVersion: 'aw-hil.scene-execution-readiness/1', scenarioId: id, scenarioVersionId: version, readyToFreeze: true, checks: [], productionAccepted: false }))
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/ai-exam', component: ExamCenterView }, { path: '/algorithms', component: { template: '<div />' } }] })
  await router.push('/ai-exam')
  const wrapper = mount(ExamCenterView, { global: { plugins: [router], stubs: { AdminPageContainer: { template: '<main><slot /></main>' }, ...(options.realReplay ? {} : { ExamArchiveReplay: { name: 'ExamArchiveReplay', props: ['runId', 'manifest', 'initialPage'], template: '<section aria-label="封存回放测试容器" />' } }) } } })
  await flushPromises(); return wrapper
}
afterEach(() => { vi.restoreAllMocks(); vi.clearAllMocks() })
it('任务安全摘要只读取服务器冻结v2清单，不把历史或缺项任务表示已完成观测', () => {
  expect(taskSafetySummary({id:'old'})).toContain('历史冻结版本')
  const task={id:'new',frozen:{contractVersion:'aw-hil.exam-run/2',determinism:{contractVersion:'aw-hil.determinism/2',seed:0},safetyObservation:{contractVersion:'aw-hil.safety-plan/2',roster:[{}],expectedSources:[{}],geometry:{expectedPairs:[]}}}}
  expect(taskSafetySummary(task)).toBe('seed=0 · 1 个参与者 / 1 个期望来源 / 0 组几何核验')
  expect(taskSafetySummary({...task,frozen:{...task.frozen,observationFault:{kind:'drop',participantId:'ego'}}})).toContain('人为观测故障 drop:ego')
  expect(makeObservationFault('','ignored')).toBeUndefined()
  expect(makeObservationFault('late',' ego ')).toEqual({kind:'late',participantId:'ego',delayFrames:1})
  expect(makeObservationFault('duplicate','ego')).toEqual({kind:'duplicate',participantId:'ego',conflicting:false})
  expect(makeObservationFault('duplicate','ego',1,true)).toEqual({kind:'duplicate',participantId:'ego',conflicting:true})
  expect(makeObservationFault('drop','ego',1,false,'all')).toEqual({kind:'drop',participantId:'ego',occurrence:'all'})
  expect(makeObservationFault('drop','ego',1,false,'first')).toEqual({kind:'drop',participantId:'ego'})
  expect(()=>makeObservationFault('drop','ego',1,false,'unknown')).toThrow('作用次数')
  expect(()=>makeObservationFault('late','ego',0)).toThrow('整数帧')
  expect(()=>makeObservationFault('duplicate','ego',1,1)).toThrow('布尔值')
  expect(checkedEventGraceFrames(2)).toBe(2)
  for(const value of [0,61,1.5,true,'2'])expect(()=>checkedEventGraceFrames(value)).toThrow('1到60')
  expect(()=>makeObservationFault('drop','')).toThrow('逻辑编号')
  expect(()=>makeObservationFault('fake','ego')).toThrow('逻辑编号')
})
const frozenFaultCases: Array<{ label: string; fault: ExamObservationFault; expected: string }> = [
  { label: '多源全部丢失', fault: { kind: 'drop', participantId: 'ego', participantIds: ['ego', 'lead'], occurrence: 'all' }, expected: '人为观测故障 drop:ego、lead · 全部真实回调' },
  { label: '单源全部迟到', fault: { kind: 'late', participantId: 'ego', occurrence: 'all', delayFrames: 4 }, expected: '人为观测故障 late:ego 延迟4帧 · 全部真实回调' },
  { label: '多源首个冲突重复', fault: { kind: 'duplicate', participantId: 'lead', participantIds: ['lead', 'ego'], occurrence: 'first', conflicting: true }, expected: '人为观测故障 duplicate:lead、ego 冲突重复 · 首个真实回调' },
]
it.each(frozenFaultCases)('页面显示服务器冻结的$label，旧单源摘要保持原文且不启动任务', async ({ fault, expected }) => {
  const w = await page()
  const frozen = { contractVersion: 'aw-hil.exam-run/2', determinism: { contractVersion: 'aw-hil.determinism/2', seed: 29001 }, safetyObservation: { contractVersion: 'aw-hil.safety-plan/2', roster: [{}, {}], expectedSources: [{}, {}], geometry: { expectedPairs: [{}] }, eventDelivery: { contractVersion: 'aw-hil.safety-event-delivery/1', graceFrames: 2 } } }
  vi.mocked(examApi.tasks).mockResolvedValue({ tasks: [
    { id: 'server-multi-task', frozen: { ...frozen, observationFault: fault } },
    { id: 'legacy-single-task', frozen: { ...frozen, observationFault: { kind: 'drop', participantId: 'ego' } } },
  ] })
  await w.findAll('button').find(button => button.text() === '刷新')!.trigger('click'); await flushPromises()
  const summaries = w.findAll('[aria-label="冻结安全摘要"]')
  expect(summaries).toHaveLength(2)
  expect(summaries[0]!.text()).toContain(expected)
  expect(summaries[1]!.text()).toBe('seed=29001 · 2 个参与者 / 2 个期望来源 / 1 组几何核验 · 事件宽限 2 帧 · 人为观测故障 drop:ego')
  expect((w.get('[aria-label="观测故障"]').element as HTMLSelectElement).value).toBe('')
  expect(examApi.freeze).not.toHaveBeenCalled()
  expect(examApi.start).not.toHaveBeenCalled()
  w.unmount()
})
it('长归档和回放逐页读取同Run封存，保留分页/切换Run清理，不加载整包', async () => {
  const w=await page(), seal='a'.repeat(64)
  vi.mocked(examApi.archiveManifest).mockResolvedValue({contractVersion:'aw-hil.exam-archive-manifest/1',runId:'long-run',sealSha256:seal,frameCount:10,archive:{result:{status:'completed'}},productionAccepted:false})
  vi.mocked(examApi.archivePage).mockImplementation(async (id,hash,offset) => ({contractVersion:'aw-hil.exam-archive-page/1',runId:id,sealSha256:hash,frameCount:10,offset,nextOffset:Math.min(offset+8,10),done:offset+8>=10,timeline:Array.from({length:Math.min(8,10-offset)},(_,i)=>({frameId:offset+i+1})),productionAccepted:false}))
  await w.get('[aria-label="Run ID"]').setValue('long-run')
  await w.findAll('button').find(button=>button.text()==='回放')!.trigger('click');await flushPromises()
  expect(examApi.evidence).not.toHaveBeenCalled()
  expect(w.get('[aria-label="归档分页"]').text()).toContain('1–8 / 10')
  await w.findAll('button').find(button=>button.text()==='下一页证据')!.trigger('click');await flushPromises()
  expect(examApi.archivePage).toHaveBeenLastCalledWith('long-run',seal,8,expect.any(AbortSignal))
  expect(w.get('[aria-label="归档分页"]').text()).toContain('9–10 / 10')
  expect(w.findAll('button').find(button=>button.text()==='下一页证据')!.attributes('disabled')).toBeDefined()
  await w.findAll('button').find(button=>button.text()==='上一页证据')!.trigger('click');await flushPromises()
  expect(w.get('[aria-label="归档分页"]').text()).toContain('1–8 / 10')
  await w.get('[aria-label="Run ID"]').setValue('other-run')
  expect(w.find('[aria-label="归档分页"]').exists()).toBe(false)
  expect(w.text()).not.toContain('sealed-same-run-archive')
  w.unmount()
})
it('六类注册、目录勾选与无真值选择，加载不自动运行或宣称通过', async () => {
  const w = await page()
  expect(w.text()).toContain('真值仅交评价器')
  expect(w.text()).toContain('没有体检通过的对象')
  expect(examApi.start).not.toHaveBeenCalled(); expect(examApi.freeze).not.toHaveBeenCalled()
  await w.findAll('button').find(button => button.text() === '注册对象版本')!.trigger('click')
  expect(w.get('[aria-label="对象类型"]').findAll('option')).toHaveLength(6)
  expect(w.get('[aria-label="选择 gt_objects"]').attributes('disabled')).toBeDefined()
  expect(w.get('[aria-label="选择 camera_image"]').attributes('disabled')).toBeUndefined()
  await w.get('[aria-label="选择 camera_image"]').setValue(true)
  const frequency=w.get('[aria-label="选择 camera_image"]').element.closest('tr')!.querySelector<HTMLInputElement>('input[type="number"]')!
  expect(frequency.step).toBe('0.1');expect(frequency.checkValidity()).toBe(true)
  w.unmount()
})
it('接口403或服务阻塞原因保留给用户，不把失败变为成功', async () => {
  const w = await page(); vi.mocked(examApi.check).mockRejectedValue(new Error('当前账户没有考试操作权限'))
  vi.mocked(examApi.algorithms).mockResolvedValue({ algorithms: [{ id: 'a', type: 'perception', state: 'registered', implementationVersion: '1', configurationHash: 'x', selectedInputs: [], deadlineMs: 50, outputMode: 'objects', configuration: { name: '真实对象', type: 'perception', implementationVersion: '1', transport: { kind: 'process' }, selectedInputs: [] }, check: null, productionAccepted: false }] })
  await w.findAll('button').find(button => button.text() === '刷新')!.trigger('click'); await flushPromises()
  await w.findAll('button').find(button => button.text() === '固定帧体检')!.trigger('click'); await flushPromises()
  expect(w.get('[role="alert"]').text()).toContain('当前账户没有考试操作权限')
  w.unmount()
})

it('已发布制作版本预检显示原生资格阻断和下一步，读取不冻结任务', async () => {
  const w=await page()
  vi.mocked(examApi.scenarios).mockResolvedValue({scenarios:[{id:'authored-scene',name:'编辑器发布场景'}]})
  vi.mocked(examApi.versions).mockResolvedValue({versions:[{id:'authored-v1',version:'1'}]})
  vi.mocked(examApi.scenarioPreflight).mockResolvedValue({contractVersion:'aw-hil.scene-execution-readiness/1',
    scenarioId:'authored-scene',scenarioVersionId:'authored-v1',readyToFreeze:false,productionAccepted:false,
    checks:[{code:'engine_asset_binding_missing',field:'assets.nativeQualification',message:'精确版本缺原生资格',nextStep:'完成同一原件的CARLA验证，不用官方相似模型替代',blocking:true}]})
  await w.findAll('button').find(button=>button.text()==='刷新')!.trigger('click');await flushPromises()
  const labels=w.findAll('label')
  await labels.find(label=>label.text().startsWith('场景请选择'))!.get('select').setValue('authored-scene');await flushPromises()
  await labels.find(label=>label.text().startsWith('发布版本'))!.get('select').setValue('authored-v1')
  await w.findAll('button').find(button=>button.text()==='检查场景正式资格')!.trigger('click');await flushPromises()
  expect(examApi.scenarioPreflight).toHaveBeenCalledWith('authored-scene','authored-v1',expect.any(AbortSignal))
  expect(w.text()).toContain('正式资格阻断')
  expect(w.text()).toContain('engine_asset_binding_missing')
  expect(w.text()).toContain('下一步：完成同一原件的CARLA验证')
  expect(examApi.freeze).not.toHaveBeenCalled();expect(examApi.start).not.toHaveBeenCalled()
  w.unmount()
})
it('表单校验拒绝真值、超频、重复和非数组命令', () => {
  expect(() => checkedSelection('perception', [{ inputId: 'gt_objects', frequencyHz: 20, required: true }], catalog)).toThrow('真值')
  expect(() => checkedSelection('perception', [{ inputId: 'camera_image', frequencyHz: 21, required: true }], catalog)).toThrow('频率')
  const form = { name: 'candidate', type: 'perception' as const, implementationVersion: '1', transport: 'process', command: 'echo x', target: '', image: '', caFile: '', certFile: '', keyFile: '', tokenFile: '', timeoutMs: 50, cpuCores: 1, memoryMb: 512, outputMode: 'objects' }
  expect(() => makeRegistration(form, [{ inputId: 'camera_image', frequencyHz: 20, required: true }], catalog)).toThrow('JSON')
})

it('云控政策独立于实现版本，显式选择才进入注册合同', () => {
  const form = { name: 'cloud', type: 'cloud_control' as const, implementationVersion: 'shared-candidate-1', policyVersion: 'aw-hil.shared-conflict-reservation/1', transport: 'process', command: '["C:/python.exe","-I","-S","C:/candidate.pyz","--shared-reservation"]', target: '', image: '', caFile: '', certFile: '', keyFile: '', tokenFile: '', timeoutMs: 1000, cpuCores: 1, memoryMb: 128, outputMode: 'commands' }
  const source = [{ ...catalog[0]!, inputId: 'cloud_bsm', applicableTypes: ['cloud_control'] }]
  const selected = [{ inputId: 'cloud_bsm', frequencyHz: 20, required: true }]
  const result = makeRegistration(form, selected, source)
  expect(result.implementationVersion).toBe('shared-candidate-1')
  expect(result.policyVersion).toBe('aw-hil.shared-conflict-reservation/1')
  expect(makeRegistration({ ...form, policyVersion: '' }, selected, source)).not.toHaveProperty('policyVersion')
  expect(() => makeRegistration({ ...form, implementationVersion: form.policyVersion }, selected, source)).toThrow('政策合同')
  expect(() => makeRegistration({ ...form, policyVersion: 'shared-candidate-1' }, selected, source)).toThrow('政策版本')
})

it('登记表单仅云控显示政策选择，切换类型后清空政策', async () => {
  const w = await page()
  await w.findAll('button').find(button => button.text() === '注册对象版本')!.trigger('click')
  expect(w.find('[aria-label="云控政策"]').exists()).toBe(false)
  await w.get('[aria-label="对象类型"]').setValue('cloud_control')
  await w.get('[aria-label="云控政策"]').setValue('aw-hil.shared-conflict-reservation/1')
  expect((w.get('[aria-label="云控政策"]').element as HTMLSelectElement).value).toBe('aw-hil.shared-conflict-reservation/1')
  await w.get('[aria-label="对象类型"]').setValue('control')
  expect(w.find('[aria-label="云控政策"]').exists()).toBe(false)
  await w.get('[aria-label="对象类型"]').setValue('cloud_control')
  expect((w.get('[aria-label="云控政策"]').element as HTMLSelectElement).value).toBe('')
})

it('官方考题只接受实际蓝图和实读出生点，不猜来源或写验收通过', () => {
  const spawn = { x: 1, y: 2, z: 0.1, yawDeg: 90 }
  const source = { schemaVersion: 'aw-hil.official-native-source/1', serverVersion: '1.0' as const, worldId: '123', mapName: 'Town', opendriveSha256: 'a'.repeat(64), blueprints: [{ id: 'vehicle.test.car' }], blueprintsSha256: 'b'.repeat(64), mapActors: [], weather: nativeWeatherFixture, spawnPoints: [{ index: 7, poseENU: spawn }] }, catalog = catalogForSource(source)
  const document = officialDocument(source, '官方考题', 'vehicle.test.car', spawn, [{ x: 1, y: 2, z: 0.1 }], 5, catalog)
  expect(document.actors[0]?.pose).toEqual(spawn)
  expect(document.actors[0]?.blueprintId).toBe('vehicle.test.car')
  expect(document.actors[0]?.route).toEqual([])
  expect(document.environment.nativeWeather.parameters).toEqual(source.weather)
  expect(document.actors[0]).toMatchObject({ assetId: catalog.assets[0]!.assetId, assetVersion: 1, assetDigest: catalog.assets[0]!.assetDigest })
  expect(document.provenance).toMatchObject({ source: 'carla-official-editor/1', sourceSha256: catalog.sourceSha256 })
  expect(() => officialDocument(source, '考题', 'vehicle.missing', spawn, [{ x: 0, y: 0, z: 0 }], 5, catalog)).toThrow('实际提供')
  expect(() => officialDocument(source, '考题', 'vehicle.test.car', { ...spawn, x: 99 }, [{ x: 0, y: 0, z: 0 }], 5, catalog)).toThrow('真实出生点')
})

it('四车只使用四个不同实读出生点，冻结1主车3交通车并保留四个被测ID', () => {
  const source={schemaVersion:'aw-hil.official-native-source/1',serverVersion:'1.0' as const,worldId:'1',mapName:'Town',opendriveSha256:'a'.repeat(64),blueprints:[{id:'vehicle.test'}],blueprintsSha256:'b'.repeat(64),mapActors:[],weather:nativeWeatherFixture,spawnPoints:[7,9,12,20].map((index,i)=>({index,poseENU:{x:i*10,y:0,z:.3,yawDeg:0}}))}, catalog = catalogForSource(source)
  const result=officialFourDocument(source,'四车','vehicle.test',[7,9,12,20],[{x:0,y:0,z:0}],5,catalog)
  expect(result.document.actors.map(row=>row.role)).toEqual(['ego','traffic','traffic','traffic'])
  expect(result.document.actors.map(row=>row.pose.x)).toEqual([0,10,20,30])
  expect(result.document.actors.every(row=>!row.route.length)).toBe(true)
  expect(result.testedVehicleIds).toEqual(['vut-1','vut-2','vut-3','vut-4'])
  expect(result.document.actors.every(row=>row.assetId===catalog.assets[0]!.assetId&&row.assetDigest===catalog.assets[0]!.assetDigest)).toBe(true)
  expect(()=>officialFourDocument(source,'四车','vehicle.test',[7,7,12,20],[{x:0,y:0,z:0}],5,catalog)).toThrow('不同')
  expect(()=>officialFourDocument(source,'四车','vehicle.test',[7,9,12,99],[{x:0,y:0,z:0}],5,catalog)).toThrow('原生目录')
  expect(cloudConstraints(5,result.testedVehicleIds,[])).toEqual({maxSpeedMps:5,allowedLanes:[],priorityOrder:result.testedVehicleIds,conflictZones:[]})
  expect(()=>cloudConstraints(5,result.testedVehicleIds,[{id:'zone',polygon:[{x:0,y:0,z:0},{x:0,y:0,z:0},{x:0,y:0,z:0}]}])).toThrow('面积')
})

it('感知评价区域须明确米制范围和类别，空白或倒置范围不能冻结', () => {
  const min = { x: 0, y: -5, z: -1 }, max = { x: 20, y: 5, z: 4 }
  expect(makePerceptionRegion(min, max, ['pedestrian'])).toEqual({ coordinate: 'world', min, max, categories: ['pedestrian'] })
  expect(() => makePerceptionRegion({ ...min, x: '' }, max, ['pedestrian'])).toThrow('真实 ENU')
  expect(() => makePerceptionRegion(min, { ...max, y: -6 }, ['pedestrian'])).toThrow('真实 ENU')
  expect(() => makePerceptionRegion(min, max, [])).toThrow('目标类别')
})

it('影子候选先接入，显式申请后才切换，不把提交申请展示为实际通过', async () => {
  const w=await page()
  vi.mocked(examApi.algorithms).mockResolvedValue({algorithms:[{id:'candidate',type:'control',state:'ready',implementationVersion:'2',configurationHash:'c',selectedInputs:[],deadlineMs:50,outputMode:'control',configuration:{name:'候选控制',type:'control',implementationVersion:'2',transport:{kind:'process'},selectedInputs:[]},check:{status:'ready'},productionAccepted:false}]})
  vi.mocked(examApi.shadow).mockResolvedValue({shadowId:'shadow-1',state:'warming'})
  vi.mocked(examApi.shadowAction).mockResolvedValue({state:'armed'})
  await w.findAll('button').find(button=>button.text()==='刷新')!.trigger('click');await flushPromises()
  await w.get('[aria-label="Run ID"]').setValue('run-1')
  await w.get('[aria-label="影子候选"]').setValue('candidate')
  await w.get('[aria-label="影子车辆 ID"]').setValue('ego')
  await w.findAll('button').find(button=>button.text()==='接入影子候选')!.trigger('click');await flushPromises()
  expect(examApi.shadow).toHaveBeenCalledWith('run-1',expect.objectContaining({algorithmId:'candidate',vehicleId:'ego'}),expect.anything())
  expect(examApi.shadowAction).not.toHaveBeenCalled()
  await w.findAll('button').find(button=>button.text()==='申请稳定后切换')!.trigger('click');await flushPromises()
  expect(examApi.shadowAction).toHaveBeenCalledWith('run-1','shadow-1','activate',expect.anything())
  expect(w.get('[role="status"]').text()).toContain('实际生效以同 Run 切换事件为准')
  w.unmount()
})

it('整体失败独立显示算法通过与超车放弃判定，切Run立即清除旧证据和状态', async () => {
  const w=await page()
  await w.get('[aria-label="Run ID"]').setValue('abandon-run')
  vi.mocked(examApi.run).mockResolvedValue({runId:'abandon-run',status:'completed'})
  vi.mocked(examApi.evidence).mockResolvedValue({runId:'abandon-run',verdict:'failed',algorithmVerdict:'passed',sceneVerdict:'failed',gaps:['native observation incomplete'],
    scriptEvaluation:{metrics:[{id:'overtake',metric:'overtaking-time',status:'available',passed:false,outcome:'overtaking-abandoned',reason:'candidate stayed behind target',sourceFrameRefs:[{frameId:100},{frameId:120}],sourceEventRefs:[{frameId:120}]}]}})
  await w.findAll('button').find(button=>button.text()==='读取状态')!.trigger('click');await flushPromises()
  await w.findAll('button').find(button=>button.text()==='评价')!.trigger('click');await flushPromises()
  const summary=w.get('[aria-label="判卷摘要"]')
  expect(summary.text()).toContain('整体判卷：failed')
  expect(summary.text()).toContain('算法判卷：passed')
  expect(summary.text()).toContain('overtaking-abandoned')
  expect(summary.text()).toContain('100，120')
  expect(w.get('details:has(pre)').attributes('open')).toBeUndefined()
  expect(w.text()).toContain('native observation incomplete')
  await w.get('[aria-label="Run ID"]').setValue('new-run')
  expect(w.find('[aria-label="判卷摘要"]').exists()).toBe(false)
  expect(w.find('pre').exists()).toBe(false)
  expect(w.text()).not.toContain('native observation incomplete')
  expect(w.text()).not.toContain('状态：completed')
})

it('迟到的上一Run响应不覆盖新Run；缺失判卷不从算法通过推导', async () => {
  const w=await page()
  await w.get('[aria-label="Run ID"]').setValue('old-run')
  let resolve!: (value: Record<string, unknown>) => void
  vi.mocked(examApi.evidence).mockReturnValue(new Promise(done=>{resolve=done}))
  await w.findAll('button').find(button=>button.text()==='评价')!.trigger('click')
  await w.get('[aria-label="Run ID"]').setValue('new-run')
  resolve({runId:'old-run',verdict:'passed',algorithmVerdict:'passed'});await flushPromises()
  expect(w.find('[aria-label="判卷摘要"]').exists()).toBe(false)
  expect(examVerdictSummary({runId:'new-run',algorithmVerdict:'passed'},'new-run')).toMatchObject({verdict:'未取得',sceneVerdict:'未取得',algorithmVerdict:'passed'})
  expect(examVerdictSummary({runId:'old-run',verdict:'passed'},'new-run')?.matchesRun).toBe(false)
})

it('原生碰撞评价的actual与frame引用显示在摘要，零值保留且关键帧有界', async () => {
  // Exact response shape and sampled reference excerpts from the archived
  // collision-positive-v2 evaluation; this UI fixture is not new Run evidence.
  const runId='d745ebdf-f861-42b7-bcb4-5b74ec09df57'
  const refs=[815559505,815559508,815559509,815559510,815559811,815559812,815559813]
    .map(frame=>({runId,vehicleId:'ego',frame,simulationTime:104349.23722418025+(frame-815559505)*.05}))
  const metric={id:'collision-zero',metric:'collision-count',required:true,comparison:'at-most',threshold:0,actual:307,passed:false,status:'available',
    reason:'observed native collision lower bound exceeds frozen limit',observationComplete:false,semantics:'observed-lower-bound',
    sourceFrameRefs:refs,sourceEventRefs:refs.map((ref,index)=>({...ref,eventId:'carla-collision:72:'+index,source:'archived-native-collision-callback'}))}
  const result={runId,verdict:'failed',algorithmVerdict:'passed',sceneVerdict:'failed',scriptEvaluation:{metrics:[metric]}}
  const w=await page();await w.get('[aria-label="Run ID"]').setValue(runId)
  vi.mocked(examApi.evidence).mockResolvedValue(result)
  await w.findAll('button').find(button=>button.text()==='评价')!.trigger('click');await flushPromises()
  expect(w.get('[aria-label="判卷摘要"]').text()).toContain('实际值：307')
  const summary=examVerdictSummary(result,runId)!
  expect(summary.metrics[0]!.keyFrames).toContain('815559505')
  expect(summary.metrics[0]!.keyFrames).toContain('815559813')
  expect(summary.metrics[0]!.keyFrames.split('，').length).toBeLessThanOrEqual(6)
  expect(examVerdictSummary({...result,scriptEvaluation:{metrics:[{...metric,actual:0}]}},runId)!.metrics[0]!.actual).toBe('0')
})

it('超车放弃原生frame与事件帧形状保留实际时长和判定原因', async () => {
  const runId='e3deacb9-1e0f-42ae-883d-91bbaec091d2'
  const result={runId,verdict:'failed',algorithmVerdict:'passed',sceneVerdict:'failed',scriptEvaluation:{metrics:[{
    id:'roundtrip',metric:'overtaking-time',actual:5.000000074505806,passed:false,status:'available',outcome:'overtaking-abandoned',reason:'frozen-completion-deadline',
    sourceFrameRefs:[{runId,frame:810348640,simulationTime:103309.11338606104},{runId,frame:810348740,simulationTime:103314.11338613555}],
    sourceEventRefs:[{runId,eventId:'roundtrip:start:810348640:overtaking-start:810348640:0',frame:810348640},
      {runId,eventId:'roundtrip:overtaking-abandoned:810348740:overtaking-abandoned:810348740:0',frame:810348740}]}]}}
  const w=await page();await w.get('[aria-label="Run ID"]').setValue(runId)
  vi.mocked(examApi.evidence).mockResolvedValue(result)
  await w.findAll('button').find(button=>button.text()==='评价')!.trigger('click');await flushPromises()
  const text=w.get('[aria-label="判卷摘要"]').text()
  expect(text).toContain('实际值：5.000000074505806')
  expect(text).toContain('810348640，810348740')
  expect(text).toContain('overtaking-abandoned')
  expect(text).toContain('frozen-completion-deadline')
  expect(text).toContain('整体判卷：failed')
})

it('官方考题发布不脚本接管主车，冻结任务单独携带导航路线后可请求启动', async () => {
  const w=await page()
  const spawn={x:1,y:2,z:.3,yawDeg:0}
  vi.mocked(examApi.nativeAssets).mockResolvedValue(catalogForSource({schemaVersion:'aw-hil.official-native-source/1',serverVersion:'1.0',worldId:'123',mapName:'Town',opendriveSha256:'a'.repeat(64),blueprints:[{id:'vehicle.test'}],blueprintsSha256:'b'.repeat(64),mapActors:[],weather:nativeWeatherFixture,spawnPoints:[{index:7,poseENU:spawn}]}))
  vi.mocked(examApi.publishOfficial).mockResolvedValue({id:'official-scene',versionId:'official-v1',name:'官方考试',sha256:'c'.repeat(64)})
  vi.mocked(examApi.metrics).mockResolvedValue({metrics:{control:{response_rate:{operator:'>=',unit:'ratio'}}}})
  vi.mocked(examApi.algorithms).mockResolvedValue({algorithms:[{id:'controller',type:'control',state:'ready',implementationVersion:'1',configurationHash:'h',selectedInputs:[],deadlineMs:100,outputMode:'control',configuration:{name:'已检查控制',type:'control',implementationVersion:'1',transport:{kind:'process'},selectedInputs:[]},check:{status:'ready'},productionAccepted:false},{id:'upstream',type:'planning',state:'ready',implementationVersion:'1',configurationHash:'h2',selectedInputs:[],deadlineMs:100,outputMode:'trajectory',configuration:{name:'输入规划',type:'planning',implementationVersion:'1',transport:{kind:'process'},selectedInputs:[]},check:{status:'ready'},productionAccepted:false}]})
  vi.mocked(examApi.freeze).mockResolvedValue({id:'task',runId:'run'})
  vi.mocked(examApi.start).mockResolvedValue({runId:'run',status:'preparing'})
  await w.findAll('button').find(button=>button.text()==='刷新')!.trigger('click');await flushPromises()
  await w.findAll('button').find(button=>button.text()==='读取当前原生来源')!.trigger('click');await flushPromises()
  const labels=w.findAll('label')
  await labels.find(label=>label.text()==='考题名称')!.get('input').setValue('官方考试')
  await labels.find(label=>label.text().startsWith('原生车辆蓝图'))!.get('select').setValue('vehicle.test')
  await labels.find(label=>label.text().startsWith('地图出生点'))!.get('select').setValue('7')
  await w.findAll('button').find(button=>button.text()==='按下方路线发布不可变考题')!.trigger('click');await flushPromises()
  expect(vi.mocked(examApi.publishOfficial).mock.calls[0]![0]).toMatchObject({actors:[{assetId:'carla-native-'+'1'.padStart(64,'0'),assetVersion:1,assetDigest:'1'.padStart(64,'0'),blueprintId:'vehicle.test',route:[]}],provenance:{source:'carla-official-editor/1',sourceSha256:'e'.repeat(64)}})
  expect(examApi.nativeAssets).toHaveBeenCalledWith(expect.any(AbortSignal))
  expect(examApi.nativeSource).not.toHaveBeenCalled()
  await w.get('input[type="checkbox"][value="controller"]').setValue(true);await flushPromises()
  await w.get('[aria-label="输入上游 upstream"]').setValue(true);await flushPromises()
  await w.findAll('.metric-row').find(row=>row.text().includes('response_rate'))!.get('input[type="checkbox"]').setValue(true)
  await w.get('[aria-label="随机种子"]').setValue('-1')
  await w.findAll('button').find(button=>button.text()==='冻结任务')!.trigger('click');await flushPromises()
  expect(examApi.freeze).not.toHaveBeenCalled()
  expect(w.get('[role="alert"]').text()).toContain('随机种子须为0到4294967295的整数')
  await w.get('[aria-label="随机种子"]').setValue('123')
  await w.get('[aria-label="观测故障"]').setValue('late')
  await w.findAll('button').find(button=>button.text()==='冻结任务')!.trigger('click');await flushPromises()
  expect(examApi.freeze).not.toHaveBeenCalled()
  expect(w.get('[role="alert"]').text()).toContain('逻辑编号')
  await w.get('[aria-label="观测故障参与者"]').setValue('ego')
  await w.findAll('button').find(button=>button.text()==='冻结任务')!.trigger('click');await flushPromises()
  expect(examApi.freeze).toHaveBeenCalledWith(expect.objectContaining({scenarioId:'official-scene',scenarioVersionId:'official-v1',algorithmIds:['controller'],supportAlgorithmIds:['upstream'],seed:123,eventGraceFrames:2,observationFault:{kind:'late',participantId:'ego',delayFrames:1},evaluation:expect.objectContaining({thresholds:{control:{response_rate:{operator:'>=',value:1,unit:'ratio'}}}}),route:[{x:0,y:0,z:0},{x:10,y:0,z:0}]}),expect.anything())
  expect(w.text()).toContain('膨胀 1.0、重叠容差 1e-7 m')
  await w.findAll('button').find(button=>button.text()==='预检并启动')!.trigger('click');await flushPromises()
  expect(examApi.start).toHaveBeenCalledWith('task',expect.anything())
  w.unmount()
})

it('版本复测对比保留两个版本、场景规则、指标差值和不可比原因，读取不启动Run', async () => {
  const w = await page()
  const button = w.findAll('button').find(row => row.text() === '读取版本对比')!
  expect(button.attributes('disabled')).toBeDefined()
  expect(examApi.compare).not.toHaveBeenCalled()
  await w.get('[aria-label="Run ID"]').setValue(' baseline ')
  await w.get('[aria-label="对比 Run ID"]').setValue(' candidate ')
  const comparison = { comparable: true, reasons: [], runs: [
    { runId: 'baseline', version: 'old-1', algorithmVerdict: 'passed', sceneVerdict: 'inconclusive' },
    { runId: 'candidate', version: 'new-2', algorithmVerdict: 'failed', sceneVerdict: 'passed' },
  ], metricDeltas: [{ metricId: 'stop_distance_m', delta: 1.5 }], scriptEvaluation: { metrics: [{ id: 'red-count', actual: 0 }] }, productionAccepted: false }
  vi.mocked(examApi.compare).mockResolvedValue(comparison)
  await button.trigger('click'); await flushPromises()
  expect(examApi.compare).toHaveBeenCalledWith('baseline', 'candidate', expect.anything())
  expect(JSON.parse(w.get('pre').text())).toEqual(comparison)
  vi.mocked(examApi.compare).mockResolvedValue({ comparable: false, reasons: ['sensor-config differs'], metricDeltas: [] })
  await button.trigger('click'); await flushPromises()
  expect(w.get('pre').text()).toContain('sensor-config differs')
  expect(w.get('pre').text()).toContain('"comparable": false')
  expect(examApi.start).not.toHaveBeenCalled(); expect(examApi.freeze).not.toHaveBeenCalled()
  w.unmount()
})

it('版本对比失败显示权限原因并清除先前对比，不能沿用旧结果', async () => {
  const w = await page()
  await w.get('[aria-label="Run ID"]').setValue('run-one')
  await w.get('[aria-label="对比 Run ID"]').setValue('run-two')
  const button = w.findAll('button').find(row => row.text() === '读取版本对比')!
  vi.mocked(examApi.compare).mockResolvedValue({ comparable: true })
  await button.trigger('click'); await flushPromises()
  expect(w.find('pre').exists()).toBe(true)
  vi.mocked(examApi.compare).mockRejectedValue(new Error('无权读取第二个 Run'))
  await button.trigger('click'); await flushPromises()
  expect(w.get('[role="alert"]').text()).toContain('无权读取第二个 Run')
  expect(w.find('pre').exists()).toBe(false)
  w.unmount()
})

const importSource: NativeExamSource = { schemaVersion: 'aw-hil.official-native-source/1', serverVersion: '1.0', worldId: '123', mapName: 'Town', opendriveSha256: 'a'.repeat(64), blueprints: [{ id: 'vehicle.test' }], blueprintsSha256: 'b'.repeat(64), mapActors: [], weather: nativeWeatherFixture, spawnPoints: [{ index: 7, poseENU: { x: 1, y: 2, z: .3, yawDeg: 0 } }] }
it.each([['1.0.0', '1.0'], ['0.9.16-release', '0.9.16']])('简化创建保留SDK版本%s原文，仅天气目标按服务端同规则归一为%s', (version, family) => {
  const source = { ...importSource, serverVersion: version! }, catalog = catalogForSource(source)
  const original = JSON.stringify(source), digest = catalog.sourceSha256
  const document = officialDocument(source, '软件版本别名回归', 'vehicle.test', source.spawnPoints![0]!.poseENU, [{ x: 1, y: 2, z: 0 }], 5, catalog)
  expect(document.environment.nativeWeather.targetCarlaVersion).toBe(family)
  expect(document.provenance.sourceSha256).toBe(digest)
  expect(catalog.source.serverVersion).toBe(version)
  expect(JSON.stringify(source)).toBe(original)
})
function editedOfficialDocument() {
  const base = officialDocument(importSource, '双车真实接触考题', 'vehicle.test', importSource.spawnPoints![0]!.poseENU, [{ x: 1, y: 2, z: 0 }], 30, catalogForSource(importSource))
  // Deliberately non-canonical labels below test byte-preserving import transport only.
  // A mocked publish reply is not native qualification; the real server rejects them.
  const actors = ['ego', 'lead'].map((id, index) => ({ ...base.actors[0]!, id, role: index ? 'traffic' : 'ego', assetId: 'exact-official-car', assetVersion: 3, assetDigest: 'd'.repeat(64), pose: { x: 22 - index * 5, y: index ? -index : 0, z: .7, yawDeg: 90 }, route: [{ x: 4, y: 5, z: 0 }], evaluationRefs: index ? [] : ['collision-zero'] }))
  return { ...base, actors, script: { schemaVersion: 'aw-hil.scene-script/1', template: 'custom', stopLines: [], events: [], evaluations: [{ id: 'collision-zero', actorId: 'ego', metric: 'collision-count', comparison: 'at-most', threshold: 0, required: true }] } }
}
type ExamPage = Awaited<ReturnType<typeof page>>
function officialPublishButton(w: ExamPage) { return w.findAll('button').find(button => button.text() === '按下方路线发布不可变考题')! }
async function chooseOfficialFile(w: ExamPage, file?: File) {
  const input = w.get('[aria-label="导入官方场景文档"]')
  Object.defineProperty(input.element, 'files', { configurable: true, value: file ? [file] : [] })
  await input.trigger('change')
}
async function readOfficialFile(w: ExamPage, file: File) {
  await chooseOfficialFile(w, file)
  await vi.waitFor(() => expect(w.find('[aria-label="场景文件读取状态"]').exists()).toBe(false))
}
async function readImportSource(w: ExamPage) {
  vi.mocked(examApi.nativeAssets).mockResolvedValue(catalogForSource(importSource))
  await w.findAll('button').find(button => button.text() === '读取当前原生来源')!.trigger('click'); await flushPromises()
}

it('真实文件选择展示原件摘要，读取原生来源后发布确切导入文档而不重写资产、位置或判定', async () => {
  const w = await page(), document = editedOfficialDocument()
  const input = w.get('[aria-label="导入官方场景文档"]')
  expect(input.attributes('type')).toBe('file'); expect(input.attributes('accept')).toContain('.json')
  await readOfficialFile(w, new File([JSON.stringify(document)], 'static-contact.json', { type: 'application/json' }))
  expect(w.text()).toContain('static-contact.json')
  const summary = w.get('[aria-label="导入场景摘要"]').text()
  for (const value of ['双车真实接触考题', 'Town', 'ego', 'lead', 'vehicle.test', 'exact-official-car@3', '(22, 0, 0.7)', '1 点', 'collision-zero', 'collision-count', 'at-most', '不作为自制资产内容包接入证明']) expect(summary).toContain(value)
  expect(officialPublishButton(w).attributes('disabled')).toBeDefined()
  expect(examApi.publishOfficial).not.toHaveBeenCalled()
  await readImportSource(w)
  expect(officialPublishButton(w).attributes('disabled')).toBeUndefined()
  vi.mocked(examApi.publishOfficial).mockResolvedValue({ id: 'imported-scene', versionId: 'imported-version', name: document.name, sha256: 'e'.repeat(64) })
  await officialPublishButton(w).trigger('click'); await flushPromises()
  expect(examApi.publishOfficial).toHaveBeenCalledWith(document, expect.any(AbortSignal), undefined)
  expect(w.text()).toContain('imported-version')
  expect(w.get('[aria-label="导入场景摘要"]').text()).toContain('exact-official-car@3')
  w.unmount()
})

it.each([
  ['语法错误', '{', '有效 JSON'],
  ['错误合同', JSON.stringify({ ...editedOfficialDocument(), schemaVersion: 'aw-hil.scene-document/2' }), 'scene-document/1'],
  ['空名称', JSON.stringify({ ...editedOfficialDocument(), name: ' ' }), 'name'],
  ['缺参与者', JSON.stringify({ ...editedOfficialDocument(), actors: [] }), 'actors'],
  ['重复编号', JSON.stringify({ ...editedOfficialDocument(), actors: [editedOfficialDocument().actors[0], editedOfficialDocument().actors[0]] }), '唯一 ID'],
  ['缺原生蓝图', JSON.stringify({ ...editedOfficialDocument(), actors: [{ ...editedOfficialDocument().actors[0], blueprintId: '' }] }), 'blueprintId'],
  ['缺原生地图', JSON.stringify({ ...editedOfficialDocument(), road: { source: 'preview' } }), 'road.mapName'],
  ['错误位姿', JSON.stringify({ ...editedOfficialDocument(), actors: [{ ...editedOfficialDocument().actors[0], pose: { x: '22', y: 0, z: .7, yawDeg: 90 } }] }), 'pose'],
  ['溢出数值', JSON.stringify(editedOfficialDocument()).replace('"durationS":30', '"durationS":1e999'), '非有限数值'],
])('文件%s明确拒绝且不能回退简化场景', async (_label, contents, expected) => {
  const w = await page(); await readImportSource(w)
  await readOfficialFile(w, new File([contents], 'invalid.json'))
  expect(w.get('[role="alert"]').text()).toContain(expected)
  expect(officialPublishButton(w).attributes('disabled')).toBeDefined()
  expect(w.find('[aria-label="原生车辆蓝图"]').exists()).toBe(false)
  expect(w.find('[aria-label="导入场景摘要"]').exists()).toBe(false)
  expect(examApi.publishOfficial).not.toHaveBeenCalled()
  w.unmount()
})

it('非JSON及超4MiB文件在读取前拒绝，恰好4MiB有效JSON可读取', async () => {
  const w = await page(), read = vi.spyOn(FileReader.prototype, 'readAsText')
  await readOfficialFile(w, new File(['{}'], 'scene.txt'))
  expect(w.get('[role="alert"]').text()).toContain('.json'); expect(read).not.toHaveBeenCalled()
  await readOfficialFile(w, new File([' '.repeat(officialSceneFileLimit + 1)], 'oversize.json'))
  expect(w.get('[role="alert"]').text()).toContain('4 MiB'); expect(read).not.toHaveBeenCalled()
  const json = JSON.stringify(editedOfficialDocument())
  // Byte length includes Chinese scene text; the browser File size is authoritative.
  const size = new Blob([json]).size
  await readOfficialFile(w, new File([json, ' '.repeat(officialSceneFileLimit - size)], 'boundary.json'))
  expect(w.find('[role="alert"]').exists()).toBe(false)
  expect(w.get('[aria-label="导入场景摘要"]').text()).toContain('双车真实接触考题')
  w.unmount()
})

it('地图不符和原生来源刷新失败均禁发布，后端拒绝保留原始原因', async () => {
  const w = await page(); await readImportSource(w)
  const document = editedOfficialDocument()
  await readOfficialFile(w, new File([JSON.stringify({ ...document, road: { ...document.road, mapName: 'OtherTown' } })], 'other-map.json'))
  expect(w.get('[role="alert"]').text()).toContain('OtherTown 与当前原生地图 Town 不符')
  expect(officialPublishButton(w).attributes('disabled')).toBeDefined()
  await readOfficialFile(w, new File([JSON.stringify(document)], 'matching-map.json'))
  vi.mocked(examApi.publishOfficial).mockRejectedValue(new Error('精确资产原生资格核验失败，不能替代模型'))
  await officialPublishButton(w).trigger('click'); await flushPromises()
  expect(w.get('[role="alert"]').text()).toContain('精确资产原生资格核验失败')
  expect(vi.mocked(examApi.publishOfficial).mock.calls[0]![0]).toEqual(document)
  vi.mocked(examApi.nativeAssets).mockRejectedValue(new Error('原生来源不可读'))
  await w.findAll('button').find(button => button.text() === '读取当前原生来源')!.trigger('click'); await flushPromises()
  expect(officialPublishButton(w).attributes('disabled')).toBeDefined()
  expect(w.text()).toContain('原生来源不可读')
  w.unmount()
})

it('四车模式导入在显式选择前阻断，不推测被测清单或发布单车版本冒充四车', async () => {
  const w = await page(); await readImportSource(w)
  await readOfficialFile(w, new File([JSON.stringify(editedOfficialDocument())], 'four-mode.json'))
  await w.findAll('label').find(label => label.text().startsWith('考试模式'))!.get('select').setValue('cloud-four')
  expect(w.get('[role="alert"]').text()).toContain('显式选择四辆')
  expect(officialPublishButton(w).attributes('disabled')).toBeDefined()
  expect(examApi.publishOfficial).not.toHaveBeenCalled()
  await w.findAll('a').find(link => link.text() === '清空导入，使用原生简化配置')!.trigger('click')
  expect(w.find('[role="alert"]').exists()).toBe(false)
  for (const id of ['vut-1', 'vut-2', 'vut-3', 'vut-4']) expect(w.find(`[aria-label="${id} 出生点"]`).exists()).toBe(true)
  w.unmount()
})

function fourImportedDocument() {
  const base=officialDocument(importSource,'原ID四车动力学','vehicle.test',importSource.spawnPoints![0]!.poseENU,[{x:1,y:2,z:0}],30,catalogForSource(importSource))
  const ids=['north-car','south-car','east-car','west-car']
  const actors=ids.map((id,index)=>({...base.actors[0]!,id,role:index?'traffic':'ego',pose:{x:index*10,y:0,z:.3,yawDeg:0},dynamicsProfile:{resourceId:'exact-profile',resourceVersion:3,resourceType:'vehicle'}}))
  return {...base,actors}
}

it('导入四车需明确选择全部原ID并包含主车，发布不改动力学精确引用', async () => {
  const w=await page();await readImportSource(w)
  const document=fourImportedDocument(),original=JSON.stringify(document)
  await readOfficialFile(w,new File([original],'four-native.json'))
  await w.findAll('label').find(label=>label.text().startsWith('考试模式'))!.get('select').setValue('cloud-four')
  const ids=document.actors.map(row=>row.id)
  for(let i=0;i<3;i++)await w.get(`[aria-label="导入被测车辆 ${i+1}"]`).setValue(ids[i])
  expect(officialPublishButton(w).attributes('disabled')).toBeDefined()
  await w.get('[aria-label="导入被测车辆 4"]').setValue(ids[2])
  expect(officialPublishButton(w).attributes('disabled')).toBeDefined()
  await w.get('[aria-label="导入被测车辆 4"]').setValue(ids[3])
  vi.mocked(examApi.publishOfficial).mockResolvedValue({id:'four-import',versionId:'four-v2',name:document.name,sha256:'e'.repeat(64)})
  await officialPublishButton(w).trigger('click');await flushPromises()
  expect(examApi.publishOfficial).toHaveBeenCalledWith(document,expect.any(AbortSignal),ids)
  expect(JSON.stringify(document)).toBe(original)
  expect(examApi.officialScene).not.toHaveBeenCalled()
  for(const id of ids)expect(w.find(`[aria-label="${id} 路线点 1 X"]`).exists()).toBe(true)
  expect(w.get('[aria-label="通行优先 1"]').findAll('option').map(row=>row.attributes('value'))).toEqual(ids)
  expect(()=>cloudConstraints(5,ids,[],ids)).not.toThrow()
  expect(()=>cloudConstraints(5,['vut-1','vut-2','vut-3','vut-4'],[],ids)).toThrow('四车优先')
  w.unmount()
})

function officialRecord(id:string,versionId:string,ids:string[]) {
  const document=fourImportedDocument()
  document.actors=document.actors.map((actor,index)=>({...actor,id:ids[index]!}))
  return {id,scenarioId:id,versionId,name:id,sourceKind:'carla-official',sha256:'e'.repeat(64),productionAccepted:false as const,
    plan:{schemaVersion:'aw-hil.official-four-vut-plan/2',testedVehicleIds:[...ids],document}}
}

async function reloadOfficialScenes(w:ExamPage,ids:string[]) {
  vi.mocked(examApi.officialScenes).mockResolvedValue({scenarios:ids.map(id=>({id,versionId:id+'-v2',name:id}))})
  await w.findAll('button').find(button=>button.text()==='刷新')!.trigger('click');await flushPromises()
}

it('重开官方精确四车版本恢复原ID，晚到旧版本清单不能覆盖当前选择', async () => {
  const w=await page(),first=['A','B','C','D'],second=['N','S','E','W']
  await reloadOfficialScenes(w,['first','second'])
  let finish!:(record:ReturnType<typeof officialRecord>)=>void
  vi.mocked(examApi.officialScene).mockImplementation(async id=>id==='first'?await new Promise(resolve=>{finish=resolve}):officialRecord('second','second-v2',second))
  await w.findAll('label').find(label=>label.text().startsWith('考试模式'))!.get('select').setValue('cloud-four')
  const scenes=w.findAll('label').find(label=>label.text().startsWith('场景')&&label.find('select').exists())!.get('select')
  await scenes.setValue('first');await flushPromises()
  expect(w.text()).toContain('正在读取所选官方精确版本')
  await scenes.setValue('second');await flushPromises()
  expect(examApi.officialScene).toHaveBeenCalledWith('second','second-v2',expect.any(AbortSignal))
  for(const id of second)expect(w.find(`[aria-label="${id} 路线点 1 X"]`).exists()).toBe(true)
  finish(officialRecord('first','first-v2',first));await flushPromises()
  expect(w.get('[aria-label="通行优先 1"]').findAll('option').map(row=>row.attributes('value'))).toEqual(second)
  expect(w.find('[aria-label="A 路线点 1 X"]').exists()).toBe(false)
  w.unmount()
})

it.each(['无权读取精确版本','官方场景历史回执身份不符'])('官方四车历史%s时禁冻结并保留原因，不使用默认ID冒充',async reason=>{
  const w=await page();await reloadOfficialScenes(w,['denied'])
  if(reason.startsWith('无权'))vi.mocked(examApi.officialScene).mockRejectedValue(new Error(reason))
  else vi.mocked(examApi.officialScene).mockResolvedValue(officialRecord('other','denied-v2',['A','B','C','D']))
  await w.findAll('label').find(label=>label.text().startsWith('考试模式'))!.get('select').setValue('cloud-four')
  await w.findAll('label').find(label=>label.text().startsWith('场景')&&label.find('select').exists())!.get('select').setValue('denied');await flushPromises()
  expect(w.get('[role="alert"]').text()).toContain(reason)
  expect(w.findAll('button').find(button=>button.text()==='冻结任务')!.attributes('disabled')).toBeDefined()
  expect(examApi.freeze).not.toHaveBeenCalled()
  w.unmount()
})

it('在途文件对话框的change或cancel不能改变正发布的快照，明确过期并清空文件框', async () => {
  const w = await page(); await readImportSource(w)
  const document = editedOfficialDocument(), read = vi.spyOn(FileReader.prototype, 'readAsText')
  await readOfficialFile(w, new File([JSON.stringify(document)], 'published.json'))
  let finish!: (value: Awaited<ReturnType<typeof examApi.publishOfficial>>) => void
  vi.mocked(examApi.publishOfficial).mockReturnValue(new Promise(resolve => { finish = resolve }))
  await officialPublishButton(w).trigger('click'); await flushPromises()
  const calls = read.mock.calls.length
  const input = w.get('[aria-label="导入官方场景文档"]').element
  Object.defineProperty(input, 'files', { configurable: true, value: [new File([JSON.stringify({ ...document, name: '过期文件' })], 'stale.json')] })
  // Model a native dialog already open before disabled=true; VTU.trigger intentionally
  // suppresses ordinary events on disabled controls, unlike this queued native result.
  input.dispatchEvent(new Event('change', { bubbles: true }))
  input.dispatchEvent(new Event('cancel', { bubbles: true })); await flushPromises()
  expect(read).toHaveBeenCalledTimes(calls)
  expect(w.get('[role="alert"]').text()).toContain('本次文件选择或取消已过期')
  expect(w.get('[aria-label="导入场景摘要"]').text()).toContain(document.name)
  expect(w.text()).toContain('published.json'); expect(w.text()).not.toContain('stale.json')
  expect((w.get('[aria-label="导入官方场景文档"]').element as HTMLInputElement).value).toBe('')
  expect(examApi.publishOfficial).toHaveBeenCalledWith(document, expect.any(AbortSignal), undefined)
  finish({ id: 'busy-scene', versionId: 'busy-version', name: document.name, sha256: 'e'.repeat(64) }); await flushPromises()
  expect(officialPublishButton(w).attributes('disabled')).toBeDefined()
  await w.findAll('a').find(link => link.text() === '清空导入，使用原生简化配置')!.trigger('click')
  expect(w.find('[aria-label="导入场景摘要"]').exists()).toBe(false)
  w.unmount()
})

it('新文件、清空、取消和卸载使旧读取失效，读取错误不沿用上次有效文档', async () => {
  const readers: FileReader[] = []
  vi.spyOn(FileReader.prototype, 'readAsText').mockImplementation(function (this: FileReader) { readers.push(this) })
  const complete = (reader: FileReader, document: unknown) => {
    Object.defineProperty(reader, 'result', { configurable: true, value: JSON.stringify(document) })
    reader.onload?.call(reader, new ProgressEvent('load') as ProgressEvent<FileReader>)
  }
  const w = await page(); await readImportSource(w)
  await chooseOfficialFile(w, new File(['{}'], 'old.json'))
  expect(officialPublishButton(w).attributes('disabled')).toBeDefined()
  await chooseOfficialFile(w, new File(['{}'], 'new.json'))
  complete(readers[0]!, editedOfficialDocument()); await flushPromises()
  expect(w.find('[aria-label="导入场景摘要"]').exists()).toBe(false)
  complete(readers[1]!, { ...editedOfficialDocument(), name: '最新文件' }); await flushPromises()
  expect(w.get('[aria-label="导入场景摘要"]').text()).toContain('最新文件')
  await w.findAll('a').find(link => link.text() === '清空导入，使用原生简化配置')!.trigger('click')
  complete(readers[1]!, editedOfficialDocument()); await flushPromises()
  expect(w.find('[aria-label="导入场景摘要"]').exists()).toBe(false)
  expect(w.find('[aria-label="原生车辆蓝图"]').exists()).toBe(true)
  await chooseOfficialFile(w, new File(['{}'], 'cancelled.json'))
  await w.get('[aria-label="导入官方场景文档"]').trigger('cancel')
  complete(readers[2]!, editedOfficialDocument()); await flushPromises()
  expect(w.get('[role="alert"]').text()).toContain('选择已取消')
  expect(officialPublishButton(w).attributes('disabled')).toBeDefined()
  await chooseOfficialFile(w, new File(['{}'], 'unreadable.json'))
  readers[3]!.onerror?.call(readers[3]!, new ProgressEvent('error') as ProgressEvent<FileReader>); await flushPromises()
  expect(w.get('[role="alert"]').text()).toContain('读取失败')
  expect(w.find('[aria-label="导入场景摘要"]').exists()).toBe(false)
  await chooseOfficialFile(w)
  expect(w.get('[role="alert"]').text()).toContain('文件选择已取消')
  await chooseOfficialFile(w, new File(['{}'], 'unmounted.json'))
  w.unmount(); complete(readers[4]!, editedOfficialDocument()); await flushPromises()
  expect(examApi.publishOfficial).not.toHaveBeenCalled()
})

it('显式全部真实回调写入冻结请求，切回首个后仍保持旧请求省略occurrence', async () => {
  const w = await page()
  vi.mocked(examApi.metrics).mockResolvedValue({ metrics: { control: { response_rate: { operator: '>=', unit: 'ratio' } } } })
  vi.mocked(examApi.algorithms).mockResolvedValue({ algorithms: [{ id: 'controller', type: 'control', state: 'ready', implementationVersion: '1', configurationHash: 'h', selectedInputs: [], deadlineMs: 100, outputMode: 'control', configuration: { name: '已检查控制', type: 'control', implementationVersion: '1', transport: { kind: 'process' }, selectedInputs: [] }, check: { status: 'ready' }, productionAccepted: false }] })
  vi.mocked(examApi.publishOfficial).mockResolvedValue({ id: 'operator-scene', versionId: 'operator-version', name: '双车考题', sha256: 'f'.repeat(64) })
  vi.mocked(examApi.freeze).mockResolvedValueOnce({ id: 'all-task' }).mockResolvedValueOnce({ id: 'first-task' })
  await w.findAll('button').find(button => button.text() === '刷新')!.trigger('click'); await flushPromises()
  await readImportSource(w)
  await readOfficialFile(w, new File([JSON.stringify(editedOfficialDocument())], 'operator-contact.json'))
  await officialPublishButton(w).trigger('click'); await flushPromises()
  await w.get('input[type="checkbox"][value="controller"]').setValue(true); await flushPromises()
  await w.findAll('.metric-row').find(row => row.text().includes('response_rate'))!.get('input[type="checkbox"]').setValue(true)
  await w.get('[aria-label="观测故障"]').setValue('drop')
  await w.get('[aria-label="观测故障参与者"]').setValue('ego')
  expect((w.get('[aria-label="故障作用次数"]').element as HTMLSelectElement).value).toBe('first')
  await w.get('[aria-label="故障作用次数"]').setValue('all')
  const freeze = w.findAll('button').find(button => button.text() === '冻结任务')!
  await freeze.trigger('click'); await flushPromises()
  expect(examApi.freeze).toHaveBeenLastCalledWith(expect.objectContaining({ scenarioId: 'operator-scene', scenarioVersionId: 'operator-version', observationFault: { kind: 'drop', participantId: 'ego', occurrence: 'all' } }), expect.any(AbortSignal))
  await w.get('[aria-label="故障作用次数"]').setValue('first')
  await freeze.trigger('click'); await flushPromises()
  expect(examApi.freeze).toHaveBeenLastCalledWith(expect.objectContaining({ observationFault: { kind: 'drop', participantId: 'ego' } }), expect.any(AbortSignal))
  w.unmount()
})

it('导入预览有界显示路线但保留完整文档，坏路线与不支持的制作来源拒绝', () => {
  const document = editedOfficialDocument()
  document.actors[0]!.route = Array.from({ length: 8 }, (_, index) => ({ x: index, y: 1, z: 0 }))
  const parsed = parseOfficialDocument(JSON.stringify(document))
  expect(parsed.document).toEqual(document)
  expect(parsed.actors[0]!.routeCount).toBe(8)
  expect(JSON.parse(parsed.actors[0]!.routePreview)).toEqual([document.actors[0]!.route[0], document.actors[0]!.route[1], document.actors[0]!.route[6], document.actors[0]!.route[7]])
  expect(() => parseOfficialDocument(JSON.stringify({ ...document, actors: [{ ...document.actors[0], route: [{ x: '', y: 0, z: 0 }] }] }))).toThrow('路线')
  expect(() => parseOfficialDocument(JSON.stringify({ ...document, road: { ...document.road, source: 'custom-glb' } }))).toThrow('CARLA 地图')
  // A character budget alone would accept this multi-byte JSON above the wire limit.
  expect(() => parseOfficialDocument(JSON.stringify({ ...document, description: '场'.repeat(Math.floor(officialSceneFileLimit / 2)) }))).toThrow('4 MiB')
})

// Minimal software evidence fixture for actual parent/child mounting; this is not a formal Run.
function replayFixture(runId = 'replay-run', seal = 'a'.repeat(64)) {
  const count = 10, safety = { contractVersion: 'aw-hil.safety-plan/2', roster: [{ actorId: 'ego' }], expectedSources: [], geometry: { expectedPairs: [] } }
  const frames = Array.from({ length: count }, (_, index) => {
    const frameId = 100 + index, simTimeSec = 1 + index * .05
    const identity = { runId, vehicleId: 'ego', frameId, simTimeSec }
    const egoBox = { schemaVersion: 'aw-hil.native-obb/1', actorId: 'ego', nativeActorId: 1, worldId: '123', frameId, simTimeSec, source: 'carla-native-snapshot.find', center: { x: index, y: 2, z: .7 }, halfExtents: { x: 2, y: 1, z: .7 }, axes: [{ x: 1, y: 0, z: 0 }, { x: 0, y: 1, z: 0 }, { x: 0, y: 0, z: 1 }] }
    return { contractVersion: 'aw-hil.exam-evidence-frame/1', runId, frameId, simTimeSec, worldId: '123', vehicles: [{ vehicleId: 'ego', groundTruth: { ...identity, ego: { position: { x: index, y: 2, z: .7 }, orientation: { yaw: 0 } }, collisions: [], coverage: {
      geometry: { ...identity, contractVersion: 'aw-hil.safety-observation/2', worldId: '123', complete: true, source: 'carla-native-snapshot.find', expectedPairs: [], frameReceipt: { ...identity, contractVersion: 'aw-hil.safety-frame-receipt/2', expectedSources: [], complete: true, receivedCount: 0, missingSources: [] }, missingSources: [], egoBox, overlaps: [], sources: [] },
      collision: { receipt: { ...identity, anomalies: [] } },
    } } }] }
  })
  const manifest: ExamArchiveManifest = { contractVersion: 'aw-hil.exam-archive-manifest/1', runId, sealSha256: seal, frameCount: count, productionAccepted: false, archive: {
    contractVersion: 'aw-hil.exam-archive/1', runId, productionAccepted: false, frozenSha256: 'b'.repeat(64), frames: frames.map(frame => ({ frameId: frame.frameId, sha256: 'c'.repeat(64) })),
    frozen: { contractVersion: 'aw-hil.exam-run/2', runId, frameCount: count, safetyObservation: safety, scenario: { actors: [{ id: 'ego', role: 'ego' }] } },
    result: { runId, status: 'completed', determinismEvidence: { clock: { fixedDeltaSeconds: .05 } } },
  } }
  const archivePage = (offset: number): ExamArchivePage => ({ contractVersion: 'aw-hil.exam-archive-page/1', runId, sealSha256: seal, frameCount: count, offset, nextOffset: Math.min(offset + 8, count), done: offset + 8 >= count, timeline: frames.slice(offset, offset + 8), productionAccepted: false })
  return { manifest, archivePage }
}
async function readReplay(w: ExamPage, runId = 'replay-run') {
  await w.get('[aria-label="Run ID"]').setValue(runId)
  await w.findAll('button').find(button => button.text() === '回放')!.trigger('click'); await flushPromises()
}

it('只为当前同Run封存回放挂载组件，精确传入manifest和首屏页；评价/归档/换Run卸载', async () => {
  const w = await page(), fixture = replayFixture()
  vi.mocked(examApi.archiveManifest).mockResolvedValue(fixture.manifest)
  vi.mocked(examApi.archivePage).mockImplementation(async (_run, _seal, offset) => fixture.archivePage(offset))
  await w.get('[aria-label="Run ID"]').setValue('replay-run')
  await w.findAll('button').find(button => button.text() === '归档')!.trigger('click'); await flushPromises()
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(false)
  await readReplay(w)
  const replay = w.getComponent(ExamArchiveReplay)
  expect(replay.props()).toEqual({ runId: 'replay-run', manifest: fixture.manifest, initialPage: fixture.archivePage(0) })
  expect(w.get('[aria-label="证据原件与分页"]').text()).toContain('独立于播放器进度')
  await w.findAll('button').find(button => button.text() === '下一页证据')!.trigger('click'); await flushPromises()
  expect(w.getComponent(ExamArchiveReplay).vm).toBe(replay.vm)
  expect(w.getComponent(ExamArchiveReplay).props('initialPage').offset).toBe(0)
  expect(w.get('[aria-label="归档分页"]').text()).toContain('9–10 / 10')
  vi.mocked(examApi.evidence).mockResolvedValue({ runId: 'replay-run', verdict: 'passed' })
  await w.findAll('button').find(button => button.text() === '评价')!.trigger('click'); await flushPromises()
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(false)
  await readReplay(w)
  await w.findAll('button').find(button => button.text() === '归档')!.trigger('click'); await flushPromises()
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(false)
  await readReplay(w)
  await w.get('[aria-label="Run ID"]').setValue('different-run')
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(false)
  w.unmount()
})

it.each(['manifest-run', 'page-run', 'seal', 'contract'] as const)('回放%s不匹配时不挂载，不沿用旧播放器', async mismatch => {
  const w = await page(), fixture = replayFixture()
  vi.mocked(examApi.archiveManifest).mockResolvedValue(fixture.manifest)
  vi.mocked(examApi.archivePage).mockResolvedValue(fixture.archivePage(0))
  await readReplay(w)
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(true)
  const manifest = { ...fixture.manifest }, archiveDataPage = { ...fixture.archivePage(0) }
  if (mismatch === 'manifest-run') manifest.runId = 'wrong-run'
  if (mismatch === 'page-run') archiveDataPage.runId = 'wrong-run'
  if (mismatch === 'seal') archiveDataPage.sealSha256 = 'd'.repeat(64)
  if (mismatch === 'contract') Object.assign(archiveDataPage, { contractVersion: 'invalid-contract' })
  vi.mocked(examApi.archiveManifest).mockResolvedValue(manifest)
  vi.mocked(examApi.archivePage).mockResolvedValue(archiveDataPage)
  await w.findAll('button').find(button => button.text() === '回放')!.trigger('click'); await flushPromises()
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(false)
  w.unmount()
})

it('同Run读取不同seal强制新播放器，上一Run迟到分页不挂载', async () => {
  const w = await page(), first = replayFixture(), second = replayFixture('replay-run', 'd'.repeat(64))
  vi.mocked(examApi.archiveManifest).mockResolvedValue(first.manifest)
  vi.mocked(examApi.archivePage).mockResolvedValue(first.archivePage(0))
  await readReplay(w)
  const firstPlayer = w.getComponent(ExamArchiveReplay).vm
  vi.mocked(examApi.archiveManifest).mockResolvedValue(second.manifest)
  vi.mocked(examApi.archivePage).mockResolvedValue(second.archivePage(0))
  await readReplay(w)
  expect(w.getComponent(ExamArchiveReplay).vm === firstPlayer).toBe(false)
  expect(w.getComponent(ExamArchiveReplay).props('manifest').sealSha256).toBe('d'.repeat(64))
  let finish!: (page: ExamArchivePage) => void
  vi.mocked(examApi.archivePage).mockReturnValue(new Promise(resolve => { finish = resolve }))
  await w.findAll('button').find(button => button.text() === '回放')!.trigger('click'); await flushPromises()
  await w.get('[aria-label="Run ID"]').setValue('new-run')
  finish(second.archivePage(0)); await flushPromises()
  expect(w.findComponent(ExamArchiveReplay).exists()).toBe(false)
  expect(w.find('[aria-label="归档分页"]').exists()).toBe(false)
  w.unmount()
})

it('真实回放子组件显示原帧OBB且逐帧可用，播放器游标与原件分页互不重置', async () => {
  const w = await page({ realReplay: true }), fixture = replayFixture()
  vi.mocked(examApi.archiveManifest).mockResolvedValue(fixture.manifest)
  vi.mocked(examApi.archivePage).mockImplementation(async (_run, _seal, offset) => fixture.archivePage(offset))
  await readReplay(w)
  const player = w.get('[aria-label="封存二维轨迹回放"]')
  expect(player.find('[role="alert"]').exists()).toBe(false)
  expect(player.get('[aria-label="原生OBB二维投影与已读取轨迹"]').findAll('polygon')).toHaveLength(1)
  expect(player.text()).toContain('原始帧 100 · 仿真 1.000000 s')
  await player.get('[aria-label="下一原始帧"]').trigger('click'); await flushPromises()
  expect(player.text()).toContain('原始帧 101 · 仿真 1.050000 s')
  await w.findAll('button').find(button => button.text() === '下一页证据')!.trigger('click'); await flushPromises()
  expect(w.get('[aria-label="归档分页"]').text()).toContain('9–10 / 10')
  expect(player.text()).toContain('原始帧 101 · 仿真 1.050000 s')
  await w.findAll('button').find(button => button.text() === '上一页证据')!.trigger('click'); await flushPromises()
  await player.get('[aria-label="封存帧进度"]').setValue('9'); await flushPromises()
  expect(player.text()).toContain('原始帧 109 · 仿真 1.450000 s')
  expect(w.get('[aria-label="归档分页"]').text()).toContain('1–8 / 10')
  expect(w.getComponent(ExamArchiveReplay).props('initialPage').offset).toBe(0)
  w.unmount()
})

it('真实回放子组件换Run立即卸载并取消其在途分页，晚到原帧不恢复旧画面', async () => {
  const w = await page({ realReplay: true }), fixture = replayFixture()
  vi.mocked(examApi.archiveManifest).mockResolvedValue(fixture.manifest)
  let pendingSignal: AbortSignal | undefined, finish!: (value: ExamArchivePage) => void
  vi.mocked(examApi.archivePage).mockImplementation((_run, _seal, offset, signal) => {
    if (offset === 0) return Promise.resolve(fixture.archivePage(0))
    pendingSignal = signal
    return new Promise(resolve => { finish = resolve })
  })
  await readReplay(w)
  await w.get('[aria-label="封存帧进度"]').setValue('9'); await flushPromises()
  expect(pendingSignal?.aborted).toBe(false)
  await w.get('[aria-label="Run ID"]').setValue('different-run'); await flushPromises()
  expect(pendingSignal?.aborted).toBe(true)
  expect(w.find('[aria-label="封存二维轨迹回放"]').exists()).toBe(false)
  finish(fixture.archivePage(8)); await flushPromises()
  expect(w.find('[aria-label="封存二维轨迹回放"]').exists()).toBe(false)
  expect(w.text()).not.toContain('原始帧 109')
  w.unmount()
})

it('单车和四车构造器缺规范目录时都明确拒绝，不能从旧raw source生成任意标签', () => {
  const spawn = importSource.spawnPoints![0]!.poseENU
  expect(() => officialDocument(importSource, '软件考题', 'vehicle.test', spawn, [{ x: 1, y: 2, z: .3 }], 5)).toThrow('目录')
  expect(() => officialFourDocument(importSource, '软件四车', 'vehicle.test', [7, 9, 12, 20], [{ x: 1, y: 2, z: .3 }], 5)).toThrow('目录')
})

const forgedNativeCatalogCases: Array<[string, (catalog: any) => void]> = [
  ['自制标签', catalog => { catalog.assets[0].assetId = 'uploaded:similar' }],
  ['错误版本', catalog => { catalog.assets[0].assetVersion = 2 }],
  ['摘要不符', catalog => { catalog.assets[0].assetDigest = 'f'.repeat(64) }],
  ['伪造蓝图', catalog => { catalog.assets[0].blueprintId = 'vehicle.not-in-catalog' }],
  ['重复来源', catalog => { catalog.assets.push(structuredClone(catalog.assets[0])) }],
  ['错误目录合同', catalog => { catalog.contractVersion = 'aw-hil.official-native-source/1' }],
]
it.each(forgedNativeCatalogCases)('官方构造拒绝%s，不修写资产或以相似蓝图代替', (_name, change) => {
  const catalog = structuredClone(catalogForSource(importSource)); change(catalog)
  const original = structuredClone(catalog)
  expect(() => officialDocument(importSource, '软件考题', 'vehicle.test', importSource.spawnPoints![0]!.poseENU, [{ x: 1, y: 2, z: .3 }], 5, catalog)).toThrow('目录拒绝')
  expect(catalog).toEqual(original)
})

it('目录与raw source的世界、地图或天气不符均拒绝，规范构造不向source夹带资产字段', () => {
  const catalog = catalogForSource(importSource), original = structuredClone(importSource)
  for (const source of [{ ...importSource, worldId: '124' }, { ...importSource, mapName: 'OtherTown' }, { ...importSource, weather: { ...importSource.weather, cloudiness: 99 } }]) {
    expect(() => officialDocument(source, '软件考题', 'vehicle.test', importSource.spawnPoints![0]!.poseENU, [{ x: 1, y: 2, z: .3 }], 5, catalog)).toThrow('不符或已漂移')
  }
  expect(checkedNativeExamCatalog(catalog, structuredClone(importSource))).toEqual(catalog)
  const document = officialDocument(importSource, '软件考题', 'vehicle.test', importSource.spawnPoints![0]!.poseENU, [{ x: 1, y: 2, z: .3 }], 5, catalog)
  document.environment.nativeWeather.parameters.cloudiness = 88
  expect(importSource).toEqual(original)
  expect(importSource).not.toHaveProperty('assets')
  expect(importSource).not.toHaveProperty('sourceSha256')
})

it('页面只展示目录中有规范引用的车辆，重新读来源清除旧选择，不回退raw source', async () => {
  const w = await page(), first = structuredClone(catalogForSource(importSource))
  first.source.blueprints.push({ id: 'vehicle.unqualified' })
  vi.mocked(examApi.nativeAssets).mockResolvedValue(first)
  const load = w.findAll('button').find(button => button.text() === '读取当前原生来源')!
  await load.trigger('click'); await flushPromises()
  expect(w.get('[aria-label="原生车辆蓝图"]').text()).not.toContain('vehicle.unqualified')
  expect(w.text()).toContain(first.sourceSha256)
  await w.findAll('label').find(label => label.text() === '考题名称')!.get('input').setValue('软件规范考题')
  await w.get('[aria-label="原生车辆蓝图"]').setValue('vehicle.test')
  await w.get('[aria-label="地图出生点"]').setValue('7')
  expect(officialPublishButton(w).attributes('disabled')).toBeUndefined()
  expect(w.text()).toContain(first.assets[0]!.assetId)
  const second = structuredClone(first); second.sourceSha256 = 'f'.repeat(64); second.source.worldId = '124'
  vi.mocked(examApi.nativeAssets).mockResolvedValue(second)
  await load.trigger('click'); await flushPromises()
  expect((w.get('[aria-label="原生车辆蓝图"]').element as HTMLSelectElement).value).toBe('')
  expect((w.get('[aria-label="地图出生点"]').element as HTMLSelectElement).value).toBe('-1')
  expect(officialPublishButton(w).attributes('disabled')).toBeDefined()
  expect(examApi.nativeSource).not.toHaveBeenCalled()
  expect(examApi.publishOfficial).not.toHaveBeenCalled()
  w.unmount()
})

it('页面目录缺失或结构无效时禁发，不拿兼容nativeSource继续构造', async () => {
  const w = await page(), catalog = catalogForSource(importSource)
  vi.mocked(examApi.nativeAssets).mockResolvedValue({ ...catalog, sourceSha256: 'invalid' })
  await w.findAll('button').find(button => button.text() === '读取当前原生来源')!.trigger('click'); await flushPromises()
  expect(w.get('[role="alert"]').text()).toContain('原生资产目录拒绝')
  expect(officialPublishButton(w).attributes('disabled')).toBeDefined()
  expect(w.find('[aria-label="原生车辆蓝图"]').exists()).toBe(false)
  expect(examApi.nativeSource).not.toHaveBeenCalled()
  expect(examApi.publishOfficial).not.toHaveBeenCalled()
  w.unmount()
})
