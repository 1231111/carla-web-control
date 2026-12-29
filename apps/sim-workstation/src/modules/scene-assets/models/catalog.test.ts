import { expect, it } from 'vitest'
import { checkedCatalog, checkedResolution, filteredItems } from './catalog'

const boundary = { engineVerified: false, productionAccepted: false,
  readiness: { ready: false, reason: 'catalog-only-not-execution-preflight' } }
const item = () => ({ source: 'resource', id: 'original-id', version: 2, versions: [2, 1],
  name: '软件契约车辆', kind: 'vehicle', status: 'active', ...structuredClone(boundary) })
const catalogue = () => ({ contractVersion: 'aw-hil.scene-assets-catalog/1', items: [item()],
  offset: 0, limit: 50, total: 1, hasMore: false, productionAccepted: false })
const reference = { source: 'resource' as const, id: 'original-id', version: 1 }
const resolved = () => ({ contractVersion: 'aw-hil.scene-assets-reference/1', ...reference,
  record: { id: reference.id, version: 1, config: { name: '历史版本' } }, ...structuredClone(boundary) })

it('目录与历史读取保留所有者原始身份和版本，不改写记录或授予执行资格', () => {
  const value = catalogue(), original = structuredClone(value)
  expect(checkedCatalog(value)).toBe(value)
  const record = resolved()
  expect(checkedResolution(record, reference)).toBe(record)
  expect(value).toEqual(original)
  expect(record.readiness.ready).toBe(false)
})

it('目录拒绝引擎资格、生产资格和可执行预检的任意抬升', () => {
  for (const patch of [{ engineVerified: true }, { productionAccepted: true },
    { readiness: { ready: true, reason: 'catalog-only-not-execution-preflight' } },
    { readiness: { ready: false, reason: 'preflight-passed' } }]) {
    const value = catalogue()
    Object.assign(value.items[0]!, patch)
    expect(() => checkedCatalog(value)).toThrow('不能授予引擎资格')
  }
})

it('精确版本目录拒绝混合类型、重复版本、缺失当前版本及来源身份重复', () => {
  for (const versions of [[2, '1'], [2, 2], [1], []]) {
    const value = catalogue(); (value.items[0]!.versions as unknown[]) = versions
    expect(() => checkedCatalog(value)).toThrow('精确版本目录不完整')
  }
  const duplicate = catalogue(); duplicate.items.push(item())
  expect(() => checkedCatalog(duplicate)).toThrow('重复的来源身份')
  const wrong = catalogue(); (wrong.items[0]!.version as unknown) = '2'
  expect(() => checkedCatalog(wrong)).toThrow('版本类型与来源不符')
})

it('精确读取拒绝不同来源、原件或版本，即使记录内容看起来相似', () => {
  for (const patch of [{ source: 'actor-asset' }, { id: 'similar-id' }, { version: 2 }]) {
    expect(() => checkedResolution({ ...resolved(), ...patch }, reference)).toThrow('所选原件或版本不一致')
  }
  expect(() => checkedResolution({ ...resolved(), record: [] }, reference)).toThrow('所选原件或版本不一致')
  expect(() => checkedResolution({ ...resolved(), productionAccepted: true }, reference)).toThrow('不能授予引擎资格')
})

it('损坏分页和未知来源不能伪装为空库成功，搜索仅过滤传入页', () => {
  for (const patch of [{ offset: -1 }, { limit: 201 }, { total: -1 }, { productionAccepted: true }]) {
    expect(() => checkedCatalog({ ...catalogue(), ...patch })).toThrow('分页无效')
  }
  const wrong = catalogue(); wrong.items[0]!.source = 'unknown'
  expect(() => checkedCatalog(wrong)).toThrow('档案来源或精确版本无效')
  const values = checkedCatalog(catalogue()).items
  expect(filteredItems(values, '车辆')).toEqual(values)
  expect(filteredItems(values, '不存在')).toEqual([])
})
