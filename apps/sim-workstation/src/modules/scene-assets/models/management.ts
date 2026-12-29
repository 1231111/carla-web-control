import { ApiResponseError } from '../../../shared/http'
export function jsonObject(text: string): Record<string, unknown> {
  let parsed: unknown
  try { parsed = JSON.parse(text) } catch { throw new Error('请填写有效的 JSON 对象') }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('内容必须是 JSON 对象')
  return parsed as Record<string, unknown>
}
export const definiteWriteRejection = (error: unknown) => error instanceof ApiResponseError && error.status < 500
export const messageOf = (error: unknown) => error instanceof Error ? error.message : '档案操作失败'
