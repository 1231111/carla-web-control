/** Navigation for the tender-aligned Vue application. Each entry is a separate route. */
export type NavGroup = 'configuration' | 'execution' | 'analysis' | 'platform'
export interface AdminNavItem {
  path: string
  name: string
  title: string
  module: string
  icon: string
  description: string
  stageNote: string
  group: NavGroup
}
export const NAV_GROUPS: { id: NavGroup; title: string }[] = [
  { id: 'configuration', title: '测试配置' },
  { id: 'execution', title: '运行与协同' },
  { id: 'analysis', title: '测评与数据' },
  { id: 'platform', title: '平台管理' },
]
export const DASHBOARD_NAV: AdminNavItem = {
  path: '/', name: 'dashboard', title: '管理首页', module: 'dashboard', icon: 'dashboard',
  description: '查看真实业务记录与引擎连接，按流程进入各功能页面。',
  stageNote: '业务总览；仿真和演示来源分别标识', group: 'platform',
}
const item = (path: string, title: string, group: NavGroup, description: string, stageNote: string): AdminNavItem => ({
  path: `/${path}`, name: path, module: path, icon: path, title, group, description, stageNote,
})
export const ADMIN_NAV_ITEMS: AdminNavItem[] = [
  item('projects', '项目', 'configuration', '管理项目、成员和关联的场景与任务。', 'P16 项目管理已实现'),
  item('scenarios', '场景库', 'configuration', '检索场景、管理版本，在独立工作站编辑。', 'P12/P16 场景管理已实现；行业标准格式待接入'),
  item('vehicles', '车辆模型', 'configuration', '独立管理车辆配置资源及版本引用。', 'P08/P16 车辆资源已实现；动力学精度待验证'),
  item('sensors', '传感器', 'configuration', '独立管理传感器配置、参数与能力声明。', 'P11/P16 传感器资源已实现；真实能力按引擎核验'),
  item('environments', '道路与环境', 'configuration', '管理道路与天气环境资源，在工作站配置场景。', 'P10/P16 环境资源已实现；异常路况按引擎能力标识'),
  item('algorithms', '算法接入', 'configuration', '注册算法版本、协议、参数和输入输出契约。', 'P16 配置已实现；契约校验不等于算法已接入'),
  item('test-plans', '测试计划', 'execution', '组织测试场景与任务，管理计划版本和状态。', 'P16 计划管理已实现'),
  item('tasks', '测试任务', 'execution', '绑定场景与算法版本，提交、监控、重试和归档。', 'P16 任务管理已实现；定时和并发调度待接入'),
  item('simulation', '真实仿真', 'execution', '进入当前真实会话的驾驶画面、点云与传感器工作站。', '复用现有真实引擎服务；不自动重建世界'),
  item('closed-loop', '车辆运行', 'execution', '查看同一真实车辆会话，显式手动控制或开启引擎自动驾驶。', '真实车辆控制已接入；外部AI闭环独立验证'),
  item('cloud-control', '云控协同', 'execution', '查看并导出真实来源标识的 BSM，核对云控接入能力。', 'BSM 演示接口已实现；外部云控注入和指令捕获未接入'),
  item('evaluation', '测评结果', 'analysis', '对已结束的 Run 执行测评，查看缺失数据及结论。', 'P17 测评已实现；缺失证据不判通过'),
  item('metrics', '指标定义', 'analysis', '管理指标公式、阈值、版本和数据来源。', 'P17 指标定义已实现'),
  item('evaluation-rules', '测评规则', 'analysis', '配置不可覆盖的测评规则版本。', 'P17 规则版本已实现'),
  item('reports', '测试报告', 'analysis', '浏览测评报告，按真实记录生成下载文件。', 'P17 测评已实现；报告导出复用 P18 数据中心'),
  item('data-center', '数据中心', 'analysis', '独立编目、关联链、批量导出、归档和清理。', 'P18 数据管理已实现'),
  item('resources', '资源监控', 'platform', '查看当前节点、进程、GPU 和资源告警。', 'P16 本机监控已实现；招标集群性能待实测'),
  item('system', '用户与审计', 'platform', '管理角色、资源权限与操作审计。', 'P16 权限模型已实现；正式认证与加密部署待接入'),
  item('requirements', '技术需求追踪', 'platform', '核对招标原始条款、对应模块、实现边界与验收证据。', '原始文档逐条追踪；页面入口不等于验收通过'),
]
const LEGACY_RESOURCE: AdminNavItem = item('resource-library', '资源库', 'configuration',
  '车辆、传感器、环境的兼容总览入口。', 'P16 资源管理已实现')
export function getNavItem(module: string): AdminNavItem {
  const entry = module === 'dashboard' ? DASHBOARD_NAV
    : module === 'resource-library' ? LEGACY_RESOURCE : ADMIN_NAV_ITEMS.find(i => i.module === module)
  if (!entry) throw new Error(`[aw-hil] 未知的管理模块: ${module}`)
  return entry
}
