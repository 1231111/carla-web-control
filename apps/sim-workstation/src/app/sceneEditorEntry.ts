/** Deployment boundary only; scene editing stays in the independent module. */
export function sceneEditorExternalUrl(
  base: string | undefined, query: Record<string, unknown>, hash: string,
): string | null {
  if (!base?.trim()) return null
  try {
    const url = new URL(base)
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password
      || !['/', '/compose'].includes(url.pathname) || url.hash) return null
    url.pathname = '/compose'
    for (const [key, value] of Object.entries(query)) {
      url.searchParams.delete(key)
      for (const part of Array.isArray(value) ? value : [value]) {
        if (part === undefined) continue
        url.searchParams.append(key, part === null ? '' : String(part))
      }
    }
    url.hash = hash
    return url.toString()
  } catch {
    return null
  }
}
