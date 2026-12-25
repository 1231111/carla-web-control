

export type RequirementStatus = 'draft' | 'approved' | 'verified' | 'rejected'

export interface RequirementRecord {
  id: string; projectId: string; code: string | null; title: string
  description: string; status: RequirementStatus; version: number
  createdAt: string; updatedAt: string
}

export type DefectSeverity = 'critical' | 'major' | 'minor'

export type DefectStatus = 'open' | 'fixing' | 'fixed' | 'retesting' | 'closed' | 'wontfix'

export interface DefectRecord {
  id: string; projectId: string; title: string; description: string
  severity: DefectSeverity; status: DefectStatus; requirementIds: string[]
  taskId: string | null; runId: string | null; owner: string | null
  remediation: string | null; retestTaskId: string | null
  retestVerdict: 'passed' | 'failed' | null; reason: string | null
  history: { status: string; at: string }[]; createdAt: string; updatedAt: string
}

export interface AcceptanceRecord {
  id: string; projectId: string; name: string; signer: string; note: string
  status: string; requirementIds: string[]; defectIds: string[]
  signedAt: string; createdAt: string; updatedAt: string
}

export interface RequirementTraceability {
  requirement: RequirementRecord
  cases: { testPlanId: string; planVersion: number; caseId: string; caseName?: string
    expected: Record<string, unknown>; checkpoints: unknown[] }[]
  tasks: { id: string; name?: string; status?: string; caseId?: string; runIds: string[] }[]
  defects: { id: string; title: string; severity: string; status: string
    retestVerdict?: string | null }[]
}
