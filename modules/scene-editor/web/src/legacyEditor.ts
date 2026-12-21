/** 目标只由部署配置决定。原链接的查询和锚点按 URL 原文保留。 */
export function legacyEditorUrl(
  platformWebUrl: string | undefined,
  source: Pick<Location, 'search' | 'hash'>,
): string | null {
  const base = platformWebUrl?.trim()
  if (!base || !/^https?:\/\//i.test(base)) return null
  let platform: URL
  try {
    platform = new URL(base)
  } catch {
    return null
  }
  if (platform.username || platform.password) return null
  const target = new URL('/scenario-editor/legacy', platform.origin)
  target.search = source.search
  target.hash = source.hash
  return target.href
}
