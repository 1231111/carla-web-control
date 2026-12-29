import type { AssetCatalog, AssetCatalogItem, AssetReference, AssetResolution, AssetSource } from '../contracts/index'

export const sourceLabels: Record<AssetSource, string> = {
  scenario: '制作场景', 'official-scene': '官方原生考题', resource: '资源档案', 'actor-asset': '模型资产',
}
export const kindLabels: Record<string, string> = {
  scene: '场景', vehicle: '车辆', sensor: '传感器', environment: '环境', pedestrian: '行人',
  'traffic-light': '交通灯', obstacle: '障碍物', building: '建筑', 'road-marking': '路面标线',
}
export const statusLabels: Record<string, string> = {
  active: '可读取', archived: '已归档', retired: '已退役', published: '已发布', draft: '草稿',
}
const object = (value: unknown): value is Record<string, any> => !!value && typeof value === 'object' && !Array.isArray(value)
const text = (value: unknown): value is string => typeof value === 'string' && value.length > 0
const source = (value: unknown): value is AssetSource => typeof value === 'string' && Object.prototype.hasOwnProperty.call(sourceLabels, value)
const version = (value: unknown) => text(value) || typeof value === 'number' && Number.isSafeInteger(value) && value > 0
function need(value: unknown, message: string): asserts value { if (!value) throw new Error(message) }
function boundary(value: Record<string, any>) {
  need(value.engineVerified === false && value.productionAccepted === false
    && object(value.readiness) && value.readiness.ready === false
    && value.readiness.reason === 'catalog-only-not-execution-preflight', '档案接口不能授予引擎资格，请重新读取')
}
function identity(value: Record<string, any>) {
  need(source(value.source) && text(value.id) && version(value.version), '档案来源或精确版本无效')
  need((value.source === 'resource' || value.source === 'actor-asset') === (typeof value.version === 'number'), '档案版本类型与来源不符')
}
export function checkedCatalog(value: unknown): AssetCatalog {
  need(object(value) && value.contractVersion === 'aw-hil.scene-assets-catalog/1' && Array.isArray(value.items), '场景资产目录合同无效')
  need(value.productionAccepted === false && Number.isSafeInteger(value.offset) && value.offset >= 0
    && Number.isSafeInteger(value.limit) && value.limit >= 1 && value.limit <= 200
    && Number.isSafeInteger(value.total) && value.total >= 0 && typeof value.hasMore === 'boolean'
    && value.items.length <= value.limit, '场景资产目录分页无效')
  const seen = new Set<string>()
  for (const item of value.items) {
    need(object(item), '场景资产目录项目无效'); identity(item); boundary(item)
    need(text(item.name) && text(item.kind) && text(item.status) && Array.isArray(item.versions)
      && item.versions.length > 0 && item.versions.every(version)
      && item.versions.every((v: unknown) => typeof v === typeof item.version)
      && new Set(item.versions).size === item.versions.length
      && item.versions.some((v: unknown) => v === item.version), '档案精确版本目录不完整')
    const key = `${item.source}:${item.id}`
    need(!seen.has(key), '目录含重复的来源身份'); seen.add(key)
  }
  return value as unknown as AssetCatalog
}
export function checkedResolution(value: unknown, reference: AssetReference): AssetResolution {
  need(object(value) && value.contractVersion === 'aw-hil.scene-assets-reference/1', '档案精确读取合同无效')
  identity(value); boundary(value)
  need(value.source === reference.source && value.id === reference.id && value.version === reference.version
    && object(value.record), '精确读取与所选原件或版本不一致，未打开其他记录')
  return value as unknown as AssetResolution
}
export const referenceTitle = (item: AssetReference) => `${item.source} · ${item.id} · ${String(item.version)}`
export function recordSummary(detail: AssetResolution) {
  const record = detail.record
  const config = object(record.config) ? record.config : {}
  return [
    { label: '名称', value: typeof record.name === 'string' ? record.name : typeof config.name === 'string' ? config.name : '以原件为准' },
    { label: '来源', value: sourceLabels[detail.source] },
    { label: '运行资格', value: '档案可读；正式执行须另行预检' },
    { label: '生效边界', value: '配置保存不代表引擎已生效；版本发布不等于物理或生产验收' },
  ]
}
export function filteredItems(items: AssetCatalogItem[], search: string) {
  const query = search.trim().toLocaleLowerCase()
  return query ? items.filter(item => [item.name, item.id, kindLabels[item.kind] ?? item.kind, sourceLabels[item.source]]
    .some(value => value.toLocaleLowerCase().includes(query))) : items
}
