/**
 * src/router.ts — P02 管理平台框架：路由表。
 * 管理平台根路由挂管理布局（AdminLayout），默认页为管理首页；
 * /sim-workstation 保持独立全屏路由（不挂管理布局、无管理侧栏、无面包屑）；
 * 根路径 / 不再重定向到工作站；未知路由走 404 页。
 * 路由元信息类型化：title（面包屑/标题）、module（所属模块）、icon（占位键）、
 * requiresAuth（RBAC 是 P16 的事，P02 只留字段，当前一律 false）、
 * standalone（是否独立于管理布局之外）。
 */
import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import type { Component } from 'vue'
import AdminLayout from './app/layout/AdminLayout.vue'
import NotFoundView from './app/views/NotFoundView.vue'
import DashboardView from './modules/dashboard/views/DashboardView.vue'
import ProjectsView from './modules/projects/views/ProjectsView.vue'
import ScenariosView from './modules/scenarios/views/ScenariosView.vue'
import ResourceLibraryView from './modules/resource-library/views/ResourceLibraryView.vue'
import AlgorithmsView from './modules/algorithms/views/AlgorithmsView.vue'
import TasksView from './modules/tasks/views/TasksView.vue'
import ResourcesView from './modules/resources/views/ResourcesView.vue'
import SystemView from './modules/system/views/SystemView.vue'
import ReportsView from './modules/evaluation/views/EvaluationView.vue'
import { ADMIN_NAV_ITEMS } from './app/layout/nav'
import Workstation from './modules/workstation/views/Workstation.vue'

declare module 'vue-router' {
  interface RouteMeta {
    /** 页面标题（面包屑与 PageContainer 共用） */
    title?: string
    /** 所属模块键 */
    module?: string
    /** 图标占位键（P16 前不引图标库） */
    icon?: string
    /** 是否需要登录（占位字段；RBAC 是 P16 的事，P02 一律 false） */
    requiresAuth?: boolean
    /** 是否独立于管理布局之外（工作站、404） */
    standalone?: boolean
  }
}

/** §8 模块键 → 占位页组件（P02 只搭结构，业务实现在后续阶段）。 */
const moduleViews: Record<string, Component> = {
  projects: ProjectsView,
  scenarios: ScenariosView,
  'resource-library': ResourceLibraryView,
  algorithms: AlgorithmsView,
  tasks: TasksView,
  resources: ResourcesView,
  system: SystemView,
  reports: ReportsView,
}

const adminChildren: RouteRecordRaw[] = [
  {
    path: '',
    name: 'dashboard',
    component: DashboardView,
    meta: { title: '管理首页', module: 'dashboard', icon: 'dashboard', requiresAuth: false },
  },
  ...ADMIN_NAV_ITEMS.map((item): RouteRecordRaw => {
    const component = moduleViews[item.module]
    if (!component) throw new Error(`[aw-hil] 模块 ${item.module} 缺少占位页组件`)
    return {
      // 子路径去掉前导 / 后挂在父路由 / 之下，完整路径即 item.path。
      path: item.path.slice(1),
      name: item.name,
      component,
      meta: { title: item.title, module: item.module, icon: item.icon, requiresAuth: false },
    }
  }),
]

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    // 管理平台：根路由挂管理布局。
    { path: '/', component: AdminLayout, children: adminChildren },
    // 仿真工作站：独立全屏路由，不挂管理布局。
    {
      path: '/sim-workstation',
      name: 'sim-workstation',
      component: Workstation,
      meta: { title: '仿真工作站', standalone: true, requiresAuth: false },
    },
    // 未知路由 → 404 页（独立路由，不挂管理布局）。
    {
      path: '/:pathMatch(.*)*',
      name: 'not-found',
      component: NotFoundView,
      meta: { title: '页面不存在', standalone: true, requiresAuth: false },
    },
  ],
})
