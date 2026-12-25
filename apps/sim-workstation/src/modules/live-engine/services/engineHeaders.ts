import { getApiActor } from '../../../shared/http/index'

/** Keep the authority of a proxied engine write identical to the selected management account. */
export function engineHeaders(init: RequestInit) {
  const headers = new Headers(init.headers)
  if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  headers.delete('X-AW-User')
  if (!['GET', 'HEAD'].includes((init.method ?? 'GET').toUpperCase())) {
    const user = getApiActor()
    if (user !== null) {
      if (!user.trim() || user.trim() !== user) throw new Error('当前操作身份无效，请重新选择用户')
      headers.set('X-AW-User', user)
    }
  }
  return headers
}
