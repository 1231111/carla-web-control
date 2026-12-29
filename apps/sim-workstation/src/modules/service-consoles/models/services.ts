export type ServiceId =
  | 'management' | 'scene-editor' | 'simulation' | 'algorithm'
  | 'cloud' | 'data' | 'resources'

export type ServiceState = 'ready' | 'partial' | 'offline'

export interface ServiceOperation {
  name: string
  state: ServiceState
  stateLabel: string
  detail: string
  input: string
  output: string
  actionLabel: string
  actionPath: string
}

export interface ServiceDefinition {
  id: ServiceId
  index: string
  title: string
  shortTitle: string
  node: string
  deployment: string
  currentState: string
  state: ServiceState
  summary: string
  boundary: string
  primaryLabel: string
  primaryPath: string
  visual: 'vehicle' | 'topology' | 'archive' | 'nodes'
  metrics: Array<{ label: string; value: string; note: string }>
  flows: Array<{ from: string; to: string; kind: string; detail: string }>
  operations: ServiceOperation[]
  timeline: string[]
}

const operation = (
  name: string, state: ServiceState, stateLabel: string, detail: string,
  input: string, output: string, actionLabel: string, actionPath: string,
): ServiceOperation => ({ name, state, stateLabel, detail, input, output, actionLabel, actionPath })

export const SERVICE_DEFINITIONS: ServiceDefinition[] = [
  {
    id: 'management', index: '01', title: '管理服务', shortTitle: '管理',
    node: '管理节点', deployment: '同机起步 / 独立节点待确认',
    currentState: '单机内嵌运行', state: 'partial',
    summary: '统一接收工作站指令，管理任务、场景、算法注册、权限审计与测评报告。',
    boundary: '只发控制指令和转存大文件，不搬运逐帧传感器数据。',
    primaryLabel: '打开测试任务', primaryPath: '/tasks', visual: 'topology',
    metrics: [
      { label: '当前落位', value: '单机内嵌', note: '集群落位待两方案确认' },
      { label: '权威数据', value: '任务与注册表', note: '场景库只有一个数据源' },
      { label: '通信方式', value: '请求 / 响应', note: '大文件转存并校验哈希' },
    ],
    flows: [
      { from: '可视化工作站', to: '管理服务', kind: '控制', detail: '创建任务、选择场景与算法、查询报告' },
      { from: '管理服务', to: '仿真与算法', kind: '控制', detail: '初始化、启动、暂停、停止与版本绑定' },
      { from: '管理服务', to: '数据存储', kind: '大文件', detail: '场景包和报告转存，哈希校验' },
    ],
    operations: [
      operation('任务编排', 'ready', '已接通', '创建、冻结、提交、重试和归档测试任务。', '场景、车辆、算法与评价规则', '可执行任务与冻结快照', '进入测试任务', '/tasks'),
      operation('注册与版本', 'partial', '部分接通', '场景和算法版本统一注册；多算法并行调度尚未完成。', '场景包、算法包与契约', '版本记录与绑定关系', '进入算法中心', '/algorithms'),
      operation('权限与审计', 'partial', '部分接通', '角色权限和操作审计已有页面；正式认证与加密部署待接入。', '用户身份与操作请求', '授权结果与审计记录', '进入权限审计', '/system'),
      operation('测评报告', 'partial', '部分接通', '报告可生成和下载；缺陷、整改与验收签收尚未闭环。', '运行证据与评价规则', '测评结论与报告文件', '进入测评报告', '/reports'),
    ],
    timeline: ['接收任务', '冻结配置', '下发指令', '汇总证据', '生成报告'],
  },
  {
    id: 'scene-editor', index: '02', title: '场景编辑服务', shortTitle: '场景',
    node: '管理节点', deployment: '独立前端与契约网关',
    currentState: '独立模块本地运行', state: 'partial',
    summary: '在三维视口中编排参与者位姿、航向、速度、天气和时长，保存到主场景库。',
    boundary: '工作站只打开编辑页面；场景库仍只有一个权威数据源，不双写。',
    primaryLabel: '打开场景编辑', primaryPath: '/scenario-editor', visual: 'vehicle',
    metrics: [
      { label: '编辑方式', value: '三维拖拽', note: '位姿与航向在检查器修正' },
      { label: '标准文件', value: '场景文件 1.0', note: '超出子集在执行前拦截' },
      { label: '真校验执行', value: '待部署', note: '校验器与运行器未配置时明确未接入' },
    ],
    flows: [
      { from: '可视化工作站', to: '场景编辑服务', kind: '控制', detail: '打开页面、保存版本、生成与校验' },
      { from: '场景编辑服务', to: '管理服务', kind: '请求 / 响应', detail: '读写主场景库，不建立第二套场景库' },
      { from: '场景编辑服务', to: '仿真运行服务', kind: '大文件', detail: '标准场景与道路文件经校验后交付执行' },
    ],
    operations: [
      operation('三维编排', 'ready', '已接通', '参与者增删、拖拽位姿、航向和速度编辑。', '地图、参与者与环境参数', '场景快照', '打开三维编辑', '/scenario-editor'),
      operation('场景生成', 'ready', '已接通', '由结构化场景生成标准场景文件，并执行子集守卫。', '场景快照', '标准场景文件', '进入场景与资产', '/scene-assets?source=scenario'),
      operation('真实校验', 'offline', '未接入', '外部校验器未部署时只做结构校验，不冒充真实校验通过。', '标准场景与道路文件', '校验结论与问题清单', '查看场景档案', '/scene-assets?source=scenario'),
      operation('标准执行', 'offline', '未接入', '官方运行器未部署时明确拒绝执行，不伪造运行结果。', '已校验场景', '运行记录与证据', '打开仿真工作站', '/'),
    ],
    timeline: ['选择地图', '编排参与者', '保存版本', '生成文件', '校验执行'],
  },
  {
    id: 'simulation', index: '03', title: '仿真运行服务', shortTitle: '仿真',
    node: '仿真计算服务器', deployment: '目标独立部署 · 当前单机',
    currentState: '单车闭环已真机验证', state: 'partial',
    summary: '持有虚拟世界，生成相机、激光雷达和毫米波雷达数据，逐帧推进车辆与交通参与者。',
    boundary: '运行时是虚拟世界唯一写入者；只发送归档数据，不直接落归档盘。',
    primaryLabel: '打开仿真工作站', primaryPath: '/', visual: 'vehicle',
    metrics: [
      { label: '世界写入', value: '单一写入者', note: '避免多进程同时改世界' },
      { label: '动力学', value: '写入并回读', note: '逐帧核验，停止后恢复' },
      { label: '集群帧率', value: '待实测', note: '硬件到位后验证每秒六十帧' },
    ],
    flows: [
      { from: '管理服务', to: '仿真运行服务', kind: '控制', detail: '初始化、启动、暂停、停止和安全恢复' },
      { from: '仿真运行服务', to: '算法运行服务', kind: '逐帧流式', detail: '传感器与车况带帧号和时间戳发送' },
      { from: '算法运行服务', to: '仿真运行服务', kind: '逐帧流式', detail: '油门、刹车和转向按同帧号回执' },
      { from: '仿真运行服务', to: '数据存储服务', kind: '归档流', detail: '有界发送缓冲，满时安全停止' },
    ],
    operations: [
      operation('世界运行', 'ready', '已接通', '同步推进虚拟世界、参与者和传感器。', '场景、车辆与环境配置', '逐帧世界状态', '打开工作站', '/'),
      operation('动力学闭环', 'ready', '已验证', '参数绑定、冻结、写入、回读、逐帧核验和恢复已形成链路。', '动力学档案', '回读证据与行为结果', '查看车辆档案', '/scene-assets?source=resource&kind=vehicle'),
      operation('传感器生成', 'partial', '部分接通', '相机、激光和雷达已接入；部分故障与环境能力仍不完整。', '传感器套件与故障配置', '逐帧原始传感器数据', '查看传感器档案', '/scene-assets?source=resource&kind=sensor'),
      operation('硬件在环', 'offline', '未接入', '域控制器台架为外部被测硬件，当前没有真实台架闭环。', '虚拟传感器信号', '台架控制回传', '查看能力注册', '/requirements'),
    ],
    timeline: ['初始化世界', '写入动力学', '生成传感器', '接收控制', '安全恢复'],
  },
  {
    id: 'algorithm', index: '04', title: '算法运行服务', shortTitle: '算法',
    node: '算法运行服务器', deployment: '目标四卡集群 · 当前单机',
    currentState: '控制类单槽运行', state: 'partial',
    summary: '接收逐帧传感器与车况，运行被测算法并按同帧号返回油门、刹车和转向。',
    boundary: '当前只有控制类算法跑通；感知、定位、规划和端到端不得冒充已接入。',
    primaryLabel: '打开算法中心', primaryPath: '/algorithms', visual: 'vehicle',
    metrics: [
      { label: '已跑通类型', value: '控制类', note: '注册、试运行、绑定与逐帧执行' },
      { label: '执行方式', value: '单槽排队', note: '多算法并行尚未完成' },
      { label: '目标算力', value: '四卡集群', note: '硬件到位后实测隔离与吞吐' },
    ],
    flows: [
      { from: '管理服务', to: '算法运行服务', kind: '控制', detail: '注册、版本、试运行和独立启停' },
      { from: '仿真运行服务', to: '算法运行服务', kind: '逐帧流式', detail: '传感器摘要、车况、帧号与时间戳' },
      { from: '算法运行服务', to: '仿真运行服务', kind: '逐帧流式', detail: '控制指令同帧回执，异常降级停车' },
    ],
    operations: [
      operation('控制算法', 'ready', '已跑通', '进程契约、健康试运行、任务绑定和逐帧控制已接通。', '车况与传感器摘要', '油门、刹车、转向', '进入算法中心', '/algorithms'),
      operation('感知与定位', 'offline', '未接入', '契约已设计，执行链未接入，当前不可注册运行。', '原始传感器数据', '目标列表或车辆位姿', '查看算法契约', '/algorithms'),
      operation('决策与端到端', 'offline', '未接入', '规划和端到端执行链未接入，不生成伪结果。', '目标、地图与车况', '轨迹或控制指令', '查看算法契约', '/algorithms'),
      operation('并行与隔离', 'offline', '未接入', '目标为多算法并行和算力隔离，当前为单执行槽。', '多个算法版本', '隔离运行实例', '查看资源监控', '/resources'),
    ],
    timeline: ['注册版本', '契约试运行', '绑定任务', '逐帧推理', '异常降级'],
  },
  {
    id: 'cloud', index: '05', title: '云控调度服务', shortTitle: '云控',
    node: '算法运行服务器', deployment: '隔离部署 · 默认关闭',
    currentState: '四车隔离部分满足', state: 'partial',
    summary: '接收四辆网联车辆的车况报文，计算通行顺序、速度与间距，并记录调度指令。',
    boundary: '当前调度器为简化实现，不支持换道；默认关闭时不得宣称正式云控已启用。',
    primaryLabel: '打开云控调度', primaryPath: '/cloud-control', visual: 'vehicle',
    metrics: [
      { label: '被测车辆', value: '四辆', note: '逐车报文、指令与确认记录' },
      { label: '异常注入', value: '隔离验证', note: '伪造字段在隔离环境中注入' },
      { label: '换道调度', value: '未接入', note: '当前只做顺序、速度与间距' },
    ],
    flows: [
      { from: '仿真运行服务', to: '云控调度服务', kind: '逐帧流式', detail: '四车位置、速度、航向与时间戳' },
      { from: '测试脚本', to: '云控调度服务', kind: '异常注入', detail: '隔离环境发送伪造车况报文' },
      { from: '云控调度服务', to: '仿真运行服务', kind: '逐帧流式', detail: '逐车调度指令与确认回执' },
    ],
    operations: [
      operation('四车协同', 'partial', '隔离部分满足', '四车报文、调度、确认和归档链路已在隔离部署验证。', '四车车况报文', '逐车调度指令', '进入云控调度', '/cloud-control'),
      operation('异常注入', 'partial', '隔离部分满足', '时间、坐标和速度等异常可在隔离环境注入。', '伪造车况字段', '异常识别与调度结果', '进入云控调度', '/cloud-control'),
      operation('正式启用', 'offline', '未接入', '默认关闭且缺少正式部署、重连和长稳证据。', '正式场景与四车任务', '持续调度记录', '查看能力注册', '/requirements'),
      operation('换道与优化', 'offline', '未接入', '尚无完整路网拓扑、轨迹优化和换道调度。', '路网与目的地', '换道轨迹与速度曲线', '查看能力注册', '/requirements'),
    ],
    timeline: ['接收报文', '校验签名', '计算顺序', '下发指令', '确认归档'],
  },
  {
    id: 'data', index: '06', title: '数据存储归档服务', shortTitle: '数据',
    node: '数据存储集群', deployment: '目标缓存与归档分层 · 当前单机',
    currentState: '单机归档已接通', state: 'partial',
    summary: '接收逐帧原始数据包，封存证据哈希，提供回放、导出和长期归档。',
    boundary: '写入队列必须有界；满载时安全停止并保留证据，不丢包凑通过。',
    primaryLabel: '打开数据中心', primaryPath: '/data-center', visual: 'archive',
    metrics: [
      { label: '当前落位', value: '单机内嵌', note: '独立数据服务尚未拆分' },
      { label: '证据完整性', value: '哈希封存', note: '原始包、清单与报告关联' },
      { label: '目标容量', value: '缓存加归档', note: '集群硬件到位后实测延迟' },
    ],
    flows: [
      { from: '仿真运行服务', to: '数据存储服务', kind: '归档流', detail: '有界发送缓冲进入有界写入队列' },
      { from: '管理服务', to: '数据存储服务', kind: '大文件', detail: '场景包、算法包和报告转存' },
      { from: '数据存储服务', to: '可视化工作站', kind: '请求 / 响应', detail: '回放、检索、导出与完整性核验' },
    ],
    operations: [
      operation('原始归档', 'ready', '已接通', '相机、激光和雷达原始包逐帧封存并记录哈希。', '逐帧原始数据包', '归档清单与证据哈希', '进入数据中心', '/data-center'),
      operation('回放与导出', 'ready', '已接通', '运行记录可回放，数据和报告可按格式导出。', '运行编号与时间范围', '回放流或导出文件', '进入数据中心', '/data-center'),
      operation('无损压缩', 'partial', '离线验证', '体积收益已证明，生产接入仍须满足速度与完整性门禁。', '原始数据包', '可逐字节还原的压缩包', '查看数据中心', '/data-center'),
      operation('集群存储', 'offline', '未接入', '高速缓存、大容量归档、多副本和故障恢复尚未部署。', '实时与历史数据', '分层存储与副本', '查看资源监控', '/resources'),
    ],
    timeline: ['接收数据包', '排队写入', '落盘确认', '哈希封存', '回放导出'],
  },
  {
    id: 'resources', index: '07', title: '资源监控服务', shortTitle: '监控',
    node: '监控终端与各服务器', deployment: '目标集群监控 · 当前本机',
    currentState: '本机资源可查询', state: 'partial',
    summary: '汇总节点、进程、图形处理器、队列、网络、温度和功耗状态，异常时报警。',
    boundary: '当前只证明本机查询；集群容量、延迟和故障报警须在目标硬件实测。',
    primaryLabel: '打开资源监控', primaryPath: '/resources', visual: 'nodes',
    metrics: [
      { label: '当前范围', value: '本机节点', note: '进程、队列与引擎连接状态' },
      { label: '目标范围', value: '五类硬件', note: '服务器、网络、存储与工作站' },
      { label: '性能结论', value: '待集群实测', note: '单机数值不代表验收指标' },
    ],
    flows: [
      { from: '各服务节点', to: '资源监控服务', kind: '状态上报', detail: '进程、队列、算力、温度与功耗' },
      { from: '资源监控服务', to: '管理服务', kind: '控制', detail: '容量不足和故障状态参与任务调度' },
      { from: '资源监控服务', to: '可视化工作站', kind: '请求 / 响应', detail: '状态查询、趋势查看与报警确认' },
    ],
    operations: [
      operation('本机监控', 'ready', '已接通', '查询节点、引擎、任务队列和图形处理器可用状态。', '本机运行状态', '实时监控结果', '进入资源监控', '/resources'),
      operation('服务健康', 'partial', '部分接通', '已有连接状态，尚无七个服务的统一健康契约。', '服务心跳与队列状态', '健康等级与故障原因', '查看管理服务', '/services/management'),
      operation('集群监控', 'offline', '未接入', '多服务器、交换机、存储和环境设备尚未统一接入。', '集群设备状态', '拓扑健康与容量趋势', '查看能力注册', '/requirements'),
      operation('故障报警', 'offline', '未接入', '温度、功耗、网络和存储故障自动报警尚未完成。', '阈值与异常事件', '报警、定位与处置记录', '查看权限审计', '/system'),
    ],
    timeline: ['采集状态', '判断健康', '定位故障', '通知调度', '确认恢复'],
  },
]

export const serviceById = (id: string): ServiceDefinition =>
  SERVICE_DEFINITIONS.find(service => service.id === id) ?? SERVICE_DEFINITIONS[0]

export const servicePath = (id: ServiceId): string => `/services/${id}`
