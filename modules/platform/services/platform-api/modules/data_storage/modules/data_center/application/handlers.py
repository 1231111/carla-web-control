"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations

def bind__load_data_center(_runtime):
    def _load_data_center() -> None:
        """Load archive policies / archives / export jobs; repair stale jobs."""
        try:
            for rec in _runtime.data_center_store.list('archive-policies'):
                if isinstance(rec, dict) and rec.get('id'):
                    _runtime.archive_policies[rec['id']] = rec
            for rec in _runtime.data_center_store.list('archives'):
                if isinstance(rec, dict) and rec.get('id'):
                    _runtime.archives[rec['id']] = rec
            for rec in _runtime.data_center_store.list('export-jobs'):
                if isinstance(rec, dict) and rec.get('id'):
                    _runtime.export_jobs[rec['id']] = rec
        except Exception as exc:
            _runtime.logger.warning('P18 storage: load failed, starting empty: %s', exc)
        for job in list(_runtime.export_jobs.values()):
            if job.get('status') == 'ready':
                try:
                    _runtime.data_center_store.load_payload(job['id'])
                except FileNotFoundError:
                    job['status'] = 'failed'
                    job['reason'] = '导出文件缺失（清理或损坏）'
                    try:
                        _runtime.data_center_store.save('export-jobs', job)
                    except OSError as exc:
                        _runtime.logger.warning('P18 storage: could not repair job %s: %s', job['id'], exc)
    return _load_data_center


def bind__dc_persist(_runtime):
    def _dc_persist(kind: str, table: dict, record_id: str, previous: dict | None) -> None:
        """Persist one data-center record; roll memory back and 500 on failure."""
        try:
            _runtime.data_center_store.save(kind, table[record_id])
        except OSError as exc:
            if previous is None:
                table.pop(record_id, None)
            else:
                table[record_id] = previous
            raise _runtime.HTTPException(500, f'failed to persist {kind}: {exc}')
    return _dc_persist


def bind__replay_file_sizes(_runtime):
    def _replay_file_sizes() -> dict[str, int]:
        """回放文件字节数（编目 size 用；stat 失败的跳过，不破坏请求）。"""
        sizes: dict[str, int] = {}
        try:
            directory = _runtime.replay_store.directory
            if directory.is_dir():
                for path in directory.glob('*.json'):
                    try:
                        sizes[f'replays/{path.stem}'] = path.stat().st_size
                    except OSError:
                        continue
        except Exception:
            _runtime.logger.warning('P18: replay file sizes unreadable', exc_info=True)
        return sizes
    return _replay_file_sizes


def bind__data_center_ctx(_runtime):
    def _data_center_ctx() -> dict:
        """Build the derivation context for catalog / lineage / export."""
        return {'scenarios': _runtime.scenarios, 'projects': _runtime.projects, 'test_tasks': _runtime.test_tasks, 'resources': _runtime.resources, 'algorithms': _runtime.algorithm_catalog.records_by_id(), 'run_history': _runtime.run_history, 'live_run': _runtime.manager.run_record, 'replays': _runtime.replay_store.list(), 'evaluations': _runtime.evaluations, 'metric_latest': _runtime.metric_latest, 'audit_logs': _runtime.audit_log_entries, 'sizes': _runtime._replay_file_sizes(), 'replay_loader': _runtime.replay_store.load}
    return _data_center_ctx


