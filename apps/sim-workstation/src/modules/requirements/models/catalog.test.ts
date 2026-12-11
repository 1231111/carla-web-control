import { describe, expect, it } from 'vitest'
import { TENDER_REQUIREMENTS, TENDER_SOURCE } from './catalog'
import source from './catalog-source.fixture.json'
import { filterTenderRequirements } from './filter'

const byBlock = new Map(TENDER_REQUIREMENTS.map((item) => [item.sourceBlock, item]))

describe('tender source provenance and complete technical coverage', () => {
  it('preserves every technical leaf quote and the document SHA, without treating headings as extra obligations', () => {
    // The fixture preserves the 100 selected blocks in their original document order.
    expect(TENDER_SOURCE.sha256).toBe(source.sha256)
    expect(TENDER_SOURCE.sha256).toBe('699af97455ca7164903bb181cdd26e5231c29b341f01f39b400ef906847ecc9a')
    expect(TENDER_REQUIREMENTS).toHaveLength(100)
    expect(byBlock.size).toBe(TENDER_REQUIREMENTS.length)
    expect(TENDER_REQUIREMENTS.map((item) => item.sourceBlock)).toEqual(source.blocks.map((block) => block.id))
    for (const block of source.blocks) expect(byBlock.get(block.id)?.quote).toBe(block.text)
  })

  it('inherits important-clause stars from the four starred sections and preserves direct source handover star', () => {
    const groups = [
      { source: 'B1099', start: 1100, end: 1104 },
      { source: 'B1105', start: 1106, end: 1111 },
      { source: 'B1112', start: 1113, end: 1118 },
      { source: 'B1169', start: 1170, end: 1174 },
    ]
    for (const group of groups) for (let block = group.start; block <= group.end; block++) {
      expect(byBlock.get(`B${block}`)?.critical).toBe(true)
      expect(byBlock.get(`B${block}`)?.criticalSourceBlock).toBe(group.source)
    }
    expect(byBlock.get('B1237')?.quote.startsWith('★')).toBe(true)
    expect(byBlock.get('B1237')?.criticalSourceBlock).toBe('B1237')
    expect(TENDER_REQUIREMENTS.filter((item) => item.critical)).toHaveLength(23)
    expect(TENDER_REQUIREMENTS.filter((item) => item.critical && item.recordType === 'requirement')).toHaveLength(22)
    expect(byBlock.get('B1136')?.critical).toBe(false)
  })

  it('keeps numeric constraints in their original context instead of inventing a software latency threshold', () => {
    expect(byBlock.get('B1136')?.quote).toContain('0.1-0.9')
    expect(byBlock.get('B1140')?.quote).toContain('至少4辆')
    expect(byBlock.get('B1166')?.quote).toContain('单场景仿真帧率≥60fps')
    expect(byBlock.get('B1172')?.quote).toContain('≥400TFLOPS')
    expect(byBlock.get('B1180')?.quote).toContain('数据读写延迟≤1ms')
    expect(byBlock.get('B1192')?.quote).toContain('端到端网络延迟≤1ms')
    expect(byBlock.get('B1151')?.quote).not.toMatch(/≤1ms|10ms|350ms/)
    expect(byBlock.get('B1237')?.quote).toContain('OpenSCENARIO/OpenDRIVE')
    const hardware = TENDER_REQUIREMENTS.filter((item) => item.kind === 'hardware')
    expect(hardware).toHaveLength(32)
    expect(hardware.every((item) => item.status === 'unverified')).toBe(true)
  })

  it('records page links and limitations separately from results, with no invented passing status', () => {
    const allowed = new Set(['/requirements', '/projects', '/resources', '/evaluation', '/metrics', '/data-center',
      '/system', '/sim-workstation', '/scenario-editor', '/algorithms', '/closed-loop', '/sensors', '/environments', '/scenarios',
      '/vehicles', '/cloud-control', '/test-plans', '/reports'])
    for (const item of TENDER_REQUIREMENTS) {
      expect(allowed.has(item.pagePath), item.id).toBe(true)
      expect(item.evidenceBoundary.length).toBeGreaterThan(20)
      expect(item.status).not.toBe('real')
    }
    expect(byBlock.get('B1158')?.status).toBe('not-connected')
    expect(byBlock.get('B1140')?.status).toBe('not-connected')
    expect(byBlock.get('B1130')?.status).toBe('unverified')
  })

  it('links editing clauses to the draft editor and keeps native live-session capability boundaries explicit', () => {
    for (const block of ['B1134', 'B1135', 'B1139']) {
      expect(byBlock.get(block)?.pagePath).toBe('/scenario-editor')
      expect(byBlock.get(block)?.pageLabel).toBe('场景草稿编辑')
      expect(byBlock.get(block)?.status).toBe('partial')
    }
    expect(byBlock.get('B1081')?.evidenceBoundary).toContain('Vue已原生接入既有真实会话')
    expect(byBlock.get('B1081')?.evidenceBoundary).toContain('不等于冷启动场景恢复、管理Run绑定或真实算法全项验收')
    expect(byBlock.get('B1134')?.evidenceBoundary).toContain('草稿不会自动应用到既有真实会话')
    expect(byBlock.get('B1135')?.evidenceBoundary).toContain('草稿不会自动应用到既有真实会话')
    expect(byBlock.get('B1139')?.evidenceBoundary).toContain('OpenSCENARIO/OpenDRIVE标准解析、转换及双向保真不由JSON导入替代')
  })
})

describe('technical requirement filtering', () => {
  it('searches full original quotes, source ids, page labels and evidence with all entered terms', () => {
    expect(filterTenderRequirements(TENDER_REQUIREMENTS, { search: '  沙尘  ' }).map((item) => item.sourceBlock)).toContain('B1136')
    expect(filterTenderRequirements(TENDER_REQUIREMENTS, { search: 'B1192 1ms' }).map((item) => item.sourceBlock)).toEqual(['B1192'])
    expect(filterTenderRequirements(TENDER_REQUIREMENTS, { search: 'openscenario' }).map((item) => item.sourceBlock)).toEqual(['B1139', 'B1237'])
    expect(filterTenderRequirements(TENDER_REQUIREMENTS, { search: '绝不存在的需求检索词' })).toEqual([])
  })

  it('combines hardware, capability and star filters without mutating original review states', () => {
    const filtered = filterTenderRequirements(TENDER_REQUIREMENTS, { kind: 'hardware', status: 'unverified', criticalOnly: true })
    expect(filtered.map((item) => item.sourceBlock)).toEqual(['B1170', 'B1171', 'B1172', 'B1173', 'B1174'])
    expect(filterTenderRequirements(TENDER_REQUIREMENTS, { group: 'algorithms', status: 'not-connected' }).map((item) => item.sourceBlock)).toEqual(['B1144', 'B1145'])
    expect(filterTenderRequirements(TENDER_REQUIREMENTS, {})).toHaveLength(100)
    expect(TENDER_REQUIREMENTS).toHaveLength(100)
  })
})
