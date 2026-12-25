

export type DataCatalogCategory =
  'Scene' | 'Vehicle' | 'Control' | 'Trajectory' | 'Sensor' | 'Event' | 'Log' | 'Metric' | 'Report'

export interface DataCatalogEntry {
  id: string; category: DataCatalogCategory;
  projectId: string | null; taskId: string | null; runId: string | null;
  source: string; createdAt: string | null;
  size: number | null; count: number | null;
  completeness: 'complete' | 'partial' | 'missing';
}

export interface DataCenterOverview {
  counts: Record<DataCatalogCategory, number>;
  total: number; totalSize: number;
  liveRun: { runId: string; state: string } | null;
}

export interface LineageLink {
  key: string; label: string; status: 'present' | 'missing';
  id: string | null; detail: string;
}

export interface Lineage {
  runId: string; links: LineageLink[]; missingCount: number;
}

export interface ArchivePolicy {
  id: string; scope: { type: 'all' | 'project'; projectId?: string };
  retentionDays: number; enabled: boolean; createdAt: string; createdBy: string;
}

export interface ArchivePolicyCreateInput {
  scope?: { type: 'all' | 'project'; projectId?: string };
  retentionDays?: number; enabled?: boolean;
}

export interface ArchiveItem {
  category: string; source: string; size: number | null; sha256: string | null;
  [k: string]: unknown;
}

export interface ArchiveRecord {
  id: string; runId: string; policyId: string | null; taskId: string | null;
  scenarioId: string | null; archivedAt: string; retainUntil: string;
  retentionDays: number; items: ArchiveItem[]; status: string;
}

export type ExportFormat = 'json' | 'csv' | 'scenario' | 'trajectory' | 'metrics' | 'logs' | 'pdf'

export interface ExportScope { runId?: string; taskId?: string; from?: string; to?: string }

export interface ExportJob {
  id: string; scope: ExportScope; format: ExportFormat;
  status: 'ready' | 'failed'; fileName: string | null; mediaType: string | null;
  fileSize: number; recordCount: number; missing: string[];
  reason: string | null; traceId: string; createdAt: string; createdBy: string;
}

export interface ExportCreateInput { scope?: ExportScope; format: ExportFormat }

export interface CleanupImpact {
  archives: { count: number; bytes: number; ids: string[] };
  exportJobs: { count: number; bytes: number; ids: string[] };
  totalCount: number; totalBytes: number;
}

export interface CleanupResult extends CleanupImpact {
  dryRun: boolean; executed: boolean;
  deletedArchives?: number; deletedExportJobs?: number; freedBytes?: number;
}

export interface CatalogQuery {
  category?: string; projectId?: string; taskId?: string; runId?: string;
  from?: string; to?: string; limit?: number; offset?: number;
}
