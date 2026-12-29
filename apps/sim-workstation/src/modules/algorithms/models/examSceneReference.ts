export interface ExamSceneReference { source: 'scenario' | 'official-scene'; id: string; version: string }
export function examSceneReference(query: Record<string, unknown>): ExamSceneReference | null {
  const values = [query.sceneSource, query.scenarioId, query.versionId]
  if (values.every(value => value === undefined)) return null
  if (!['scenario', 'official-scene'].includes(String(query.sceneSource)) || values.some(value => typeof value !== 'string' || !value.trim())) {
    throw new Error('准备页引用缺少唯一来源、场景或精确版本，请重新选择；未使用其他版本替代。')
  }
  return { source: query.sceneSource as ExamSceneReference['source'], id: query.scenarioId as string, version: query.versionId as string }
}
export function checkExamSceneSource(reference: ExamSceneReference, authoredIds: string[], officialVersions: Record<string, { id: string }>) {
  if (authoredIds.includes(reference.id) && officialVersions[reference.id]) throw new Error('两个来源含相同场景编号，无法确认执行来源；未选择或冻结任务。')
  const present = reference.source === 'scenario' ? authoredIds.includes(reference.id) : !!officialVersions[reference.id]
  if (!present) throw new Error('准备页引用在指定来源中不存在或无权读取；未打开其他考题。')
  if (reference.source === 'official-scene' && officialVersions[reference.id]!.id !== reference.version) throw new Error('准备页指定的官方精确版本不存在；未使用当前版本替代。')
}
