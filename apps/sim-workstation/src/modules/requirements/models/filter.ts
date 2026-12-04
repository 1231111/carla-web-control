import type { RequirementGroup, RequirementKind, RequirementStatus, TenderRequirement } from './catalog'
import { REQUIREMENT_GROUP_LABELS, REQUIREMENT_STATUS_LABELS } from './catalog'

export interface TenderRequirementFilter {
  search?: string
  group?: RequirementGroup | '' | null
  kind?: RequirementKind | '' | null
  status?: RequirementStatus | '' | null
  criticalOnly?: boolean
}

/** Filters source records only; it neither changes capability states nor calls an engine. */
export function filterTenderRequirements(
  records: readonly TenderRequirement[], filters: TenderRequirementFilter,
): readonly TenderRequirement[] {
  const words = (filters.search ?? '').trim().toLocaleLowerCase().split(/\s+/).filter(Boolean)
  return records.filter((item) => {
    if (filters.group && item.group !== filters.group) return false
    if (filters.kind && item.kind !== filters.kind) return false
    if (filters.status && item.status !== filters.status) return false
    if (filters.criticalOnly && !item.critical) return false
    const text = [item.title, item.quote, item.sourceBlock, item.section, item.sectionTitle,
      item.pageLabel, item.evidenceBoundary, REQUIREMENT_GROUP_LABELS[item.group], REQUIREMENT_STATUS_LABELS[item.status]]
      .join(' ').toLocaleLowerCase()
    return words.every((word) => text.includes(word))
  })
}
