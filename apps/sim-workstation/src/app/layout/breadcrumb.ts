/**
 * src/app/layout/breadcrumb.ts — P02 管理平台框架：面包屑纯函数。
 * 按路由层级（route.matched）自动生成；无 meta.title 的记录（如管理布局父路由）
 * 跳过；缺失时回落到工作台，永不崩溃。
 */
import type { RouteLocationMatched } from 'vue-router'
import { DASHBOARD_NAV } from './nav'

export interface BreadcrumbItem {
  title: string
  /** 目标路径；含动态段（如 :pathMatch）时不可点击，渲染为纯文本 */
  path: string
}

export function buildBreadcrumbs(matched: RouteLocationMatched[]): BreadcrumbItem[] {
  const items: BreadcrumbItem[] = []
  for (const record of matched) {
    const title = record.meta?.title
    if (typeof title !== 'string' || title.length === 0) continue
    items.push({ title, path: record.path })
  }
  // 首项不是工作台时补上，保证面包屑总有根。
  if (items.length === 0 || items[0].path !== '/') {
    items.unshift({ title: DASHBOARD_NAV.title, path: '/' })
  }
  return items
}
