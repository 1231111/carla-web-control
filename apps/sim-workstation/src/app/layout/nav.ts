/**
 * src/app/layout/nav.ts — P02 管理平台框架：导航单一事实来源。
 * 总规格 §8 的 8 个管理模块。描述与实现阶段说明与各模块占位页共用，
 * 避免导航与页面各写一份而漂移。图标仅为占位字符串（P16 前不引图标库），
 * 侧栏用文字 + 左侧高亮条渲染，不用 emoji 作图标。
 */
export interface AdminNavItem {
  /** 完整路径，如 /projects */
  path: string
  /** 路由名 */
  name: string
  /** 导航标题（与路由 meta.title 一致） */
  title: string
  /** 模块键（与路由 meta.module 一致） */
  module: string
  /** 图标占位键 */
  icon: string
  /** 模块说明（总规格 §8 摘要） */
  description: string
  /** 实现阶段说明（占位页据此标注“未接入 / 待某阶段实现”） */
  stageNote: string
}

/** 管理首页（根路由 / 的默认页，占位）。 */
export const DASHBOARD_NAV: AdminNavItem = {
  path: '/',
  name: 'dashboard',
  title: '管理首页',
  module: 'dashboard',
  icon: 'dashboard',
  description: '平台总览与快捷入口（P02 占位）。',
  stageNote: '待 P14/P16 丰富为真实仪表盘',
}

/** 总规格 §8 的 8 个管理模块导航（顺序即 §8 顺序）。 */
export const ADMIN_NAV_ITEMS: AdminNavItem[] = [
  {
    path: '/projects',
    name: 'projects',
    title: '项目',
    module: 'projects',
    icon: 'project',
    description: '项目的创建、编辑、归档、权限、成员及关联。',
    stageNote: 'P16 管理业务已实现',
  },
  {
    path: '/scenarios',
    name: 'scenarios',
    title: '场景库',
    module: 'scenarios',
    icon: 'scenario',
    description: '场景的列表、搜索、过滤、分类、版本、详情、编辑、校验、发布与导入导出；发布版本不可原地篡改。',
    stageNote: '场景模型（P05）与保存（P12）已实现；库管理（P16）已实现',
  },
  {
    path: '/resource-library',
    name: 'resource-library',
    title: '资源库',
    module: 'resource-library',
    icon: 'resource-library',
    description: '车辆、传感器、环境资源的配置、版本、能力、校验、引用与导入导出。',
    stageNote: '车辆（P08）/ 环境（P10）/ 传感器（P11）已实现；资源库管理（P16）已实现',
  },
  {
    path: '/algorithms',
    name: 'algorithms',
    title: '算法',
    module: 'algorithms',
    icon: 'algorithm',
    description: '算法的注册、版本、类型、协议、环境、启动、输入输出契约、健康、日志、参数与兼容性；协议选项不等于接入成功，须健康检查和契约验证。',
    stageNote: 'P16 管理业务已实现',
  },
  {
    path: '/tasks',
    name: 'tasks',
    title: '测试计划/任务',
    module: 'tasks',
    icon: 'task',
    description: '测试计划组织用例；任务绑定场景版本、算法版本、执行配置和测评规则，支持提交、取消、重试策略、状态与结果聚合。',
    stageNote: 'Run 控制（P13）已实现；计划与任务管理（P16）已实现',
  },
  {
    path: '/resources',
    name: 'resources',
    title: '资源',
    module: 'resources',
    icon: 'resource',
    description: '节点、GPU、引擎、队列与运行资源的监控和告警。',
    stageNote: '资源监控（P16）已实现',
  },
  {
    path: '/system',
    name: 'system',
    title: '系统',
    module: 'system',
    icon: 'system',
    description: '用户、角色、资源级权限与审计；后端必须校验权限。',
    stageNote: 'P16 管理业务已实现',
  },
  {
    path: '/reports',
    name: 'reports',
    title: '报告',
    module: 'reports',
    icon: 'report',
    description: '关联 Run 的指标、事件、规则版本与完整性；验收条款追踪需求→模块→功能→测试→证据→结果。',
    stageNote: 'P17 测评已实现；P18 数据中心已实现',
  },
]

/** 按模块键取导航项；不存在时明确抛错（占位页必须有对应的导航定义）。 */
export function getNavItem(module: string): AdminNavItem {
  const item =
    module === DASHBOARD_NAV.module
      ? DASHBOARD_NAV
      : ADMIN_NAV_ITEMS.find((i) => i.module === module)
  if (!item) throw new Error(`[aw-hil] 未知的管理模块: ${module}`)
  return item
}
