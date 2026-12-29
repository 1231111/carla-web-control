/** Six business centres group existing public entries by responsibility.
 * Stage 1 migrates only scene/assets business; the other centres retain
 * their current implementations. The default route stays the workstation
 * ('/'), independent of menu order. Legacy page names remain
 * resolvable so old bookmarks and in-page links land on the merged entry. */
export type PlatformModule = 'run' | 'prepare' | 'algorithms' | 'cloud' | 'results' | 'system'
export interface AdminNavItem {
  path: string
  name: string
  title: string
  module: string
  platformModule: PlatformModule
  icon: string
  description: string
  stageNote: string
}
export interface PlatformModuleDef {
  id: PlatformModule
  index: string
  title: string
  description: string
  icon: string
  children: string[]
}
export const PLATFORM_MODULES: PlatformModuleDef[] = [
  { id: 'prepare', index: '01', title: '场景与资产中心', icon: 'scene',
    description: '统一场景、道路、模型和资源档案，明确精确版本与制作下一步',
    children: ['scene-assets'] },
  { id: 'algorithms', index: '02', title: '被测对象中心', icon: 'cpu',
    description: '按合同登记被测软件、硬件与候选版本',
    children: ['algorithms'] },
  { id: 'run', index: '03', title: '测试编排与运行中心', icon: 'monitor',
    description: '组织项目与任务，分开完成配置、冻结和运行',
    children: ['dashboard', 'tasks', 'projects'] },
  { id: 'cloud', index: '04', title: '云控协同中心', icon: 'bolt',
    description: '协同调度、约束、指令与执行回执',
    children: ['cloud-control'] },
  { id: 'results', index: '05', title: '测评与质量闭环中心', icon: 'report',
    description: '指标、证据、报告与需求缺陷验收闭环',
    children: ['reports', 'data-center', 'business-loop'] },
  { id: 'system', index: '06', title: '平台治理中心', icon: 'shield',
    description: '监控、权限审计与能力注册',
    children: ['resources', 'system', 'requirements'] },
]
const owner = new Map(PLATFORM_MODULES.flatMap(m => m.children.map(name => [name, m.id] as const)))
// Merged legacy pages keep their workflow group for breadcrumbs; the menu
// shows only the parent entry they now land on.
for (const n of ['simulation', 'closed-loop', 'sim-workstation']) owner.set(n, 'run')
owner.set('test-plans', 'run')
for (const n of ['scenarios', 'scenario-editor', 'resource-library', 'vehicles', 'sensors', 'environments']) owner.set(n, 'prepare')
for (const n of ['evaluation', 'metrics', 'evaluation-rules']) owner.set(n, 'results')
for (const [name, group] of [
  ['service-management', 'system'], ['service-scene-editor', 'prepare'],
  ['service-simulation', 'run'], ['service-algorithm', 'algorithms'],
  ['service-cloud', 'cloud'], ['service-data', 'results'],
  ['service-resources', 'system'],
] as const) owner.set(name, group)
export const DASHBOARD_NAV: AdminNavItem = {
  path: '/', name: 'dashboard', title: '仿真工作站', module: 'dashboard',
  platformModule: 'run', icon: 'monitor',
  description: '统一视口 · 配置槽位 · 运行控制 · 单车/云控/HIL 模式',
  stageNote: '测试主战场：看画面、配参数、运行与监控都在本页',
}
const ICONS: Record<string, string> = {
  projects: 'grid', scenarios: 'scene', vehicles: 'car', sensors: 'activity',
  environments: 'weather', algorithms: 'cpu', 'test-plans': 'task', tasks: 'task',
  simulation: 'monitor', 'closed-loop': 'refresh', 'cloud-control': 'bolt',
  evaluation: 'activity', metrics: 'activity', 'evaluation-rules': 'shield',
  reports: 'report', 'data-center': 'data', resources: 'monitor',
  system: 'shield', requirements: 'task', 'resource-library': 'grid', 'business-loop': 'refresh',
  'scene-assets': 'scene',
}
const item = (path: string, title: string, description: string, stageNote: string): AdminNavItem => ({
  path: `/${path}`, name: path, module: path, icon: ICONS[path] ?? 'grid', title, description, stageNote,
  platformModule: owner.get(path) ?? 'system',
})
/** Every page name that ever had a URL, including merged legacy entries. */
const ALL_NAV_ITEMS: AdminNavItem[] = [
  item('scene-assets', '场景与资产', '统一查看场景、官方考题、模型资产与资源精确版本，继续制作或配置任务。', '统一只读目录已实现；引擎资格与任务预检分别核验'),
  item('projects', '项目', '管理项目、成员和关联的场景与任务。', 'P16 项目管理已实现'),
  item('scenarios', '场景库', '检索场景、管理版本和模板，导入导出标准格式。', 'P12/P16 场景管理已实现；行业标准格式按能力核验'),
  item('vehicles', '车辆档案', '车辆资产与动力学档案只读核对；参数配置在仿真工作站弹层内完成。', '动力学配置入口在仿真工作站；本页只读档案与版本'),
  item('sensors', '传感器', '传感器套件、安装位姿、参数与能力声明。', 'P11/P16 传感器资源已实现；真实能力按引擎核验'),
  item('environments', '道路环境', '道路区域、天气、光照与路面摩擦配置。', 'P10/P16 环境资源已实现；异常路况按引擎能力标识'),
  item('algorithms', '被测对象', '登记感知、定位、规划、控制、端到端与云控对象版本，体检后进入任务配置。', '登记与体检复用考试对象目录；真实对象和适配器资格分别核验'),
  item('test-plans', '测试计划', '组织测试场景与任务，管理计划版本和状态。', 'P16 计划管理已实现'),
  item('tasks', '测试任务', '绑定场景与算法版本，提交、监控、重试和归档。', 'P16 任务管理已实现；定时和并发调度待接入'),
  item('simulation', '实时视口', '已并入仿真工作站视口。', '旧链接重定向到仿真工作站'),
  item('closed-loop', '运行控制', '已并入仿真工作站运行控制面板。', '旧链接重定向到仿真工作站'),
  item('cloud-control', '云控调度', '自建云控服务、VUT、BSM 注入和协同调度。', '按服务版本和真实四车闭环证据核验'),
  item('evaluation', '测评', '对已结束的 Run 执行测评，查看缺失数据及结论。', 'P17 测评已实现；缺失证据不判通过'),
  item('metrics', '指标定义', '管理指标公式、阈值、版本和数据来源。', 'P17 指标定义已实现'),
  item('evaluation-rules', '测评规则', '配置不可覆盖的测评规则版本。', 'P17 规则版本已实现'),
  item('reports', '测评报告', '测评结果、指标定义与规则版本页签；按真实记录生成下载文件。', 'P17 测评已实现；报告导出复用 P18 数据中心'),
  item('data-center', '数据中心', '独立编目、关联链、批量导出、归档和清理。', 'P18 数据管理已实现'),
  item('business-loop', '闭环验收', '需求、缺陷整改复测与验收签字，含需求追溯链。', '业务闭环实体已接入；验收门禁未过拒绝签字'),
  item('resources', '资源监控', '查看当前节点、进程、GPU 和资源告警。', 'P16 本机监控已实现；招标集群性能待实测'),
  item('system', '权限审计', '管理角色、资源权限与操作审计。', 'P16 权限模型已实现；会话、部署与签字权限边界分别核验'),
  item('requirements', '能力注册', '技术需求追踪与报告证据映射，保留招标五模块响应口径。', '原始文档逐条追踪；页面入口不等于验收通过'),
]
const EDITOR_NAV: AdminNavItem = {
  path: '/scenario-editor', name: 'scenario-editor', title: '场景编辑', module: 'scenario-editor',
  platformModule: 'prepare', icon: 'scene',
  description: '拖拽编辑道路、参与者与环境，保存场景版本。', stageNote: '独立编辑工作站',
}
const RESOURCE_NAV: AdminNavItem = {
  path: '/scene-assets?source=resource', name: 'resource-library', title: '车辆与环境', module: 'resource-library',
  platformModule: 'prepare', icon: 'grid',
  description: '车辆、传感器、天气与路面公共资产档案。', stageNote: 'P16 资源管理已实现',
}
/** Menu-visible page entries besides dashboard / editor / resource library. */
const MENU_ORDER = ['scene-assets', 'algorithms', 'tasks', 'projects', 'cloud-control', 'reports', 'data-center',
  'business-loop', 'resources', 'system', 'requirements']
export const ADMIN_NAV_ITEMS: AdminNavItem[] = MENU_ORDER.map(name =>
  ALL_NAV_ITEMS.find(entry => entry.name === name)!)
export function getNavItem(module: string): AdminNavItem {
  const entry = module === 'dashboard' ? DASHBOARD_NAV
    : module === 'scenario-editor' ? EDITOR_NAV
    : module === 'resource-library' ? RESOURCE_NAV
    : ALL_NAV_ITEMS.find(i => i.module === module)
  if (!entry) throw new Error(`[aw-hil] 未知的管理模块: ${module}`)
  return entry
}
export function moduleOf(module: string): PlatformModuleDef {
  const id = owner.get(module) ?? getNavItem(module).platformModule
  return PLATFORM_MODULES.find(m => m.id === id)!
}
/** Merged legacy page -> the menu entry that now owns it. */
const MERGED_PARENT: Record<string, string> = {
  simulation: 'dashboard', 'closed-loop': 'dashboard', 'sim-workstation': 'dashboard',
  scenarios: 'scene-assets', 'resource-library': 'scene-assets', 'scenario-editor': 'scene-assets',
  vehicles: 'scene-assets', sensors: 'scene-assets', environments: 'scene-assets',
  'test-plans': 'tasks', evaluation: 'reports', metrics: 'reports', 'evaluation-rules': 'reports',
}
export function menuParent(module: string): string { return MERGED_PARENT[module] ?? module }
/** Where a page name actually lands today, preserving record selection. */
export function sectionDestination(name: string, projectId: unknown, runId?: unknown) {
  const query: Record<string, string> = {}
  let path = getNavItem(name).path
  if (name === 'simulation' || name === 'closed-loop' || name === 'sim-workstation') {
    path = '/'
    if (name === 'closed-loop') query.panel = 'control'
  } else if (name === 'algorithms') { path = '/algorithms' }
  else if (name === 'scenarios') { path = '/scene-assets'; query.source = 'scenario' }
  else if (name === 'resource-library') { path = '/scene-assets'; query.source = 'resource' }
  else if (name === 'vehicles' || name === 'sensors' || name === 'environments') {
    path = '/scene-assets'; query.source = 'resource'
    query.kind = name === 'vehicles' ? 'vehicle' : name === 'sensors' ? 'sensor' : 'environment'
  }
  else if (name === 'evaluation') { path = '/reports'; query.tab = 'results' }
  else if (name === 'metrics') { path = '/reports'; query.tab = 'metrics' }
  else if (name === 'evaluation-rules') { path = '/reports'; query.tab = 'rules' }
  else if (name === 'test-plans') { path = '/tasks'; query.tab = 'plans' }
  if ((name === 'reports' || name === 'evaluation') && typeof runId === 'string' && runId.trim()) {
    query.runId = runId
  }
  if (typeof projectId === 'string' && projectId.trim() && ['tasks', 'test-plans'].includes(name)) {
    query.projectId = projectId
  }
  return Object.keys(query).length ? { path, query } : path
}
/** Historical capability records retain their original pagePath as evidence. */
export function pageDestination(pagePath: string): string {
  const match = /^(\/[^?#]*)(\?[^#]*)?(#.*)?$/.exec(pagePath)
  if (!match) return pagePath
  const semantic = match[1]!.slice(1)
  if (!['scenarios', 'resource-library', 'vehicles', 'sensors', 'environments', 'simulation',
    'closed-loop', 'sim-workstation', 'test-plans', 'evaluation', 'metrics', 'evaluation-rules'].includes(semantic)) return pagePath
  const target = sectionDestination(semantic, undefined)
  const params = new URLSearchParams(match[2]?.slice(1) ?? '')
  const path = typeof target === 'string' ? target : target.path
  if (typeof target !== 'string') for (const [key, value] of Object.entries(target.query)) params.set(key, value)
  const query = params.toString()
  return path + (query ? '?' + query : '') + (match[3] ?? '')
}
