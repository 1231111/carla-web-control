"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations

def bind__metric_key(_runtime):
    def _metric_key(metric_id: str, version: int) -> str:
        """Stored record id for one metric version (one file per version)."""
        return f'{metric_id}@v{version}'
    return _metric_key


def bind__load_evaluation(_runtime):
    def _load_evaluation() -> None:
        """Load metric definitions / rules / evaluations; seed rule v1."""
        try:
            for rec in _runtime.evaluation_store.list('metrics'):
                mid = rec.get('metricId') or rec.get('id')
                key = (mid, rec.get('version', 1))
                _runtime.metric_defs[key] = rec
                cur = _runtime.metric_latest.get(mid or '')
                if cur is None or rec.get('version', 1) >= cur.get('version', 1):
                    _runtime.metric_latest[mid] = rec
            for rec in _runtime.evaluation_store.list('evaluation-rules'):
                if isinstance(rec, dict) and rec.get('id'):
                    _runtime.eval_rules[rec['id']] = rec
            for rec in _runtime.evaluation_store.list('evaluations'):
                if isinstance(rec, dict) and rec.get('id'):
                    _runtime.evaluations[rec['id']] = rec
        except Exception as exc:
            _runtime.logger.warning('P17 storage: load failed, starting empty: %s', exc)
        if not _runtime.metric_latest:
            now = _runtime._now()
            for base in _runtime.DEFAULT_METRICS:
                metric_id = base['id']
                rec = dict(base, version=1, createdAt=now, updatedAt=now)
                rec['id'] = _runtime._metric_key(metric_id, 1)
                rec['metricId'] = metric_id
                _runtime.metric_defs[metric_id, 1] = rec
                _runtime.metric_latest[metric_id] = rec
                try:
                    _runtime.evaluation_store.save('metrics', rec)
                except OSError as exc:
                    _runtime.logger.warning('P17 storage: could not persist seed metric: %s', exc)
        if not _runtime.eval_rules:
            now = _runtime._now()
            rule = {'id': str(_runtime.uuid.uuid4()), 'version': 'v1', 'metrics': list(_runtime.DEFAULT_RULE_METRICS), 'required': list(_runtime.DEFAULT_RULE_REQUIRED), 'note': '默认规则 v1（我方提议，A117）', 'createdAt': now, 'updatedAt': now}
            _runtime.eval_rules[rule['id']] = rule
            try:
                _runtime.evaluation_store.save('evaluation-rules', rule)
            except OSError as exc:
                _runtime.logger.warning('P17 storage: could not persist seed rule: %s', exc)
    return _load_evaluation


def bind__eval_persist(_runtime):
    def _eval_persist(kind: str, table: dict, record_id: str, previous: dict | None) -> None:
        """Persist one evaluation record; roll memory back and 500 on failure."""
        try:
            _runtime.evaluation_store.save(kind, table[record_id])
        except OSError as exc:
            if previous is None:
                table.pop(record_id, None)
            else:
                table[record_id] = previous
            raise _runtime.HTTPException(500, f'failed to persist {kind}: {exc}')
    return _eval_persist


def bind__rule_by_version(_runtime):
    def _rule_by_version(version: str) -> dict | None:
        for rule in _runtime.eval_rules.values():
            if str(rule.get('version')) == str(version):
                return rule
        return None
    return _rule_by_version


def bind__task_evaluation_verdict(_runtime):
    def _task_evaluation_verdict(per_run: list[dict]) -> str:
        """Summarize a task from every bound Run, never only evaluated ones.
    
        A task may pass only when it has Runs and every Run passed. Any
        failed Run fails the task. A Run that is unevaluated or has
        insufficient evidence (``incomplete``) keeps the task incomplete;
        when nothing has been evaluated yet the task stays
        ``not_evaluated``.
        """
        if not per_run:
            return 'not_evaluated'
        verdicts = [p['verdict'] for p in per_run]
        if any((v == 'failed' for v in verdicts)):
            return 'failed'
        if all((v == 'not_evaluated' for v in verdicts)):
            return 'not_evaluated'
        if any((v in ('not_evaluated', 'incomplete') for v in verdicts)):
            return 'incomplete'
        return 'passed'
    return _task_evaluation_verdict


