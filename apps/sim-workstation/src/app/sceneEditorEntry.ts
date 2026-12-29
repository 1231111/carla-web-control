/** Deployment boundary only; scene editing stays in the independent module. */
export function sceneEditorExternalUrl(
  base: string | undefined, query: Record<string, unknown>, hash: string,
): string | null {
  if (!base?.trim()) return null
  try {
    const url = new URL(base)
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password
      || !['/', '/compose'].includes(url.pathname) || url.hash) return null
    const page = query.editorPage ?? 'compose'
    if (typeof page !== 'string' || !['compose', 'roads', 'assets', 'modeling'].includes(page)) return null
    url.pathname = '/' + page
    url.searchParams.delete('editorPage')
    for (const [key, value] of Object.entries(query)) {
      if (key === 'editorPage') continue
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
