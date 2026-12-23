"""Persistent modeling operations and frozen jobs; no authoritative asset store.

One bounded worker uses the existing Blender process owner. Lost HTTP responses
are reconciled by operation ID; restarting never re-executes accepted work.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import queue
import shutil
import threading
import uuid

from .modeling import (ModelingError, ModelingStore, _atomic_json, _now, _sha,
                       canonical_sha, build_package, require_revision, run_blender_job,
                       validate_report, verify_delivery)

TERMINAL = {'SUCCEEDED', 'FAILED', 'CANCELLED'}
EDITABLE = {'draft', 'editing', 'validation_failed', 'rejected'}


class ModelingJobs:
    def __init__(self, store, prepare_ai):
        self.store, self.prepare_ai = store, prepare_ai
        self.pending = queue.Queue(maxsize=8)
        self.cancelled = {}
        self.blocked = False
        self._worker = None
        self.recover()

    def operation_path(self, owner, key):
        if not isinstance(key, str) or not 1 <= len(key) <= 128 or not key.isascii():
            raise ModelingError(428, 'A stable Idempotency-Key is required')
        return self.store.root / 'operations' / (canonical_sha([owner, key]) + '.json')

    def operation(self, owner, key):
        with self.store.transaction():
            path = self.operation_path(owner, key)
            if not path.is_file():
                raise ModelingError(404, 'Operation receipt not found; absence does not prove non-execution')
            return json.loads(path.read_text(encoding='utf-8'))

    def begin(self, owner, key, action, payload):
        path = self.operation_path(owner, key)
        fingerprint = canonical_sha([action, payload])
        with self.store.transaction():
            if path.is_file():
                previous = json.loads(path.read_text(encoding='utf-8'))
                if previous['fingerprint'] != fingerprint:
                    raise ModelingError(409, 'Idempotency key already identifies different input')
                return previous, False
            row = {'operationId': key, 'action': action, 'owner': owner,
                   'fingerprint': fingerprint, 'status': 'PENDING', 'createdAt': _now(),
                   'draftId': payload.get('draftId'), 'request': copy.deepcopy(payload), 'result': None}
            _atomic_json(path, row)
            return row, True

    def finish(self, owner, key, result, *, error=None):
        with self.store.transaction():
            row = self.operation(owner, key)
            row.update(status='FAILED' if error else 'SUCCEEDED', result=result,
                       error=error, finishedAt=_now())
            _atomic_json(self.operation_path(owner, key), row)

    def job_path(self, job_id):
        if not isinstance(job_id, str) or not job_id.startswith('job-') or len(job_id) != 36:
            raise ModelingError(422, 'Invalid modeling job identifier')
        try:
            int(job_id[4:], 16)
        except ValueError as exc:
            raise ModelingError(422, 'Invalid modeling job identifier') from exc
        return self.store.root / 'jobs' / job_id / 'job.json'

    def load(self, job_id):
        with self.store.transaction():
            path = self.job_path(job_id)
            if not path.is_file():
                raise ModelingError(404, 'Modeling job not found')
            return json.loads(path.read_text(encoding='utf-8'))

    def save(self, row):
        _atomic_json(self.job_path(row['jobId']), row)

    def work_store(self, job):
        return ModelingStore(self.job_path(job['jobId']).parent / 'work')

    def recover(self):
        for path in (self.store.root / 'jobs').glob('*/job.json'):
            row = json.loads(path.read_text(encoding='utf-8'))
            if row['status'] in TERMINAL:
                self.blocked = self.blocked or row.get('cleanupConfirmed') is False
                if row.get('operationId'):
                    try:
                        operation = self.operation(row['owner'], row['operationId'])
                        if operation['status'] == 'PENDING':
                            draft = self.store.load(row['draftId'])
                            if row['status'] == 'SUCCEEDED' and (draft.get('generated') or {}).get('jobId') == row['jobId']:
                                self.finish(row['owner'], row['operationId'], self.store.public(draft))
                            elif row['status'] != 'SUCCEEDED':
                                self.finish(row['owner'], row['operationId'], row,
                                            error=row.get('error') or {'status': 409, 'message': 'Generation did not complete'})
                    except ModelingError:
                        pass
                continue
            native_unknown = row['status'] == 'RUNNING'
            row.update(status='FAILED', finishedAt=_now(),
                       error='service_restarted_native_cleanup_unconfirmed' if native_unknown else 'service_restarted_before_execution',
                       cleanupConfirmed=not native_unknown)
            self.save(row)
            self.blocked = self.blocked or native_unknown
            try:
                draft = self.store.load(row['draftId'])
                if (draft.get('job') or {}).get('jobId') == row['jobId']:
                    draft.update(status='validation_failed', job=row, validation=None, generated=None)
                    self.store.save(draft)
            except ModelingError:
                pass
            if row.get('operationId'):
                try:
                    self.finish(row['owner'], row['operationId'],
                                {'jobId': row['jobId'], 'status': 'FAILED',
                                 'cleanupConfirmed': row['cleanupConfirmed']},
                                error={'status': 409, 'message': row['error']})
                except ModelingError:
                    pass

    def submit(self, draft, owner, key, expected, source_sha=None):
        with self.store.transaction():
            draft = self.store.load(draft['id'])
            payload = {'draftId': draft['id'], 'expectedRevision': expected, 'sourceSha256': source_sha}
            previous, fresh = self.begin(owner, key, 'submit', payload)
            if not fresh:
                if previous.get('result'):
                    return self.store.public(self.store.load(draft['id']))
                if (draft.get('job') or {}).get('operationId') == key:
                    return self.store.public(draft)
                raise ModelingError(409, 'Submission outcome unknown; reconcile original operation')
            try:
                require_revision(draft, expected)
                if draft['status'] not in EDITABLE:
                    raise ModelingError(409, 'Draft is not editable; cannot start another generation')
                if self.blocked or self.pending.full():
                    raise ModelingError(503, 'Generation queue unavailable or previous native cleanup unconfirmed')
                source = self.store.draft_dir(draft['id']) / 'source.blend'
                actual = _sha(source) if source.is_file() else None
                if draft['route'] == 'blender' and (not actual or source_sha != actual):
                    raise ModelingError(409, 'Blender submission must identify the uploaded source SHA-256')
                if actual != draft.get('sourceSha256'):
                    raise ModelingError(409, 'Source file changed outside the upload transaction')
                job_id = 'job-' + uuid.uuid4().hex
                row = {'jobId': job_id, 'draftId': draft['id'], 'owner': owner, 'operationId': key,
                       'inputRevision': draft['revision'], 'inputSourceSha256': actual,
                       'parameters': copy.deepcopy({k: draft.get(k) for k in ('name', 'type', 'route', 'params', 'dynamics', 'aiSpec')}),
                       'status': 'QUEUED', 'createdAt': _now(), 'cleanupConfirmed': True,
                       'cancelRequested': False, 'error': None}
                row['inputSha256'] = canonical_sha({k: row[k] for k in ('draftId', 'inputRevision', 'inputSourceSha256', 'parameters')})
                frozen = copy.deepcopy(draft)
                frozen['inputIdentity'] = {k: row[k] for k in ('jobId', 'inputRevision', 'inputSourceSha256', 'inputSha256')}
                work = self.work_store(row)
                target = work.draft_dir(draft['id'])
                target.mkdir(parents=True)
                if actual:
                    shutil.copyfile(source, target / 'source.blend')
                    if _sha(target / 'source.blend') != actual:
                        raise ModelingError(409, 'Source changed while freezing job input')
                work.save(frozen)
                self.save(row)
                previous['jobId'] = job_id
                _atomic_json(self.operation_path(owner, key), previous)
                draft.update(status='submitted', job=row, validation=None, review=None, generated=None)
                draft['revision'] += 1
                self.store.save(draft)
                self.cancelled[job_id] = threading.Event()
                self.pending.put_nowait(row)
                if self._worker is None or not self._worker.is_alive():
                    self._worker = threading.Thread(target=self._drain, daemon=True, name='aw-modeling-worker')
                    self._worker.start()
                return self.store.public(draft)
            except ModelingError as exc:
                self.finish(owner, key, None, error={'status': exc.status, 'message': str(exc)})
                raise

    def cancel(self, job):
        with self.store.transaction():
            job = self.load(job['jobId'])
            if job['status'] not in TERMINAL:
                job['cancelRequested'] = True
                self.save(job)
                event = self.cancelled.get(job['jobId'])
                if event:
                    event.set()
            return job

    def _drain(self):
        # A persistent router owns one daemon worker; a queued receipt survives
        # restart but is failed explicitly rather than automatically repeated.
        while True:
            row = self.pending.get()
            try:
                self._run(row)
            finally:
                self.pending.task_done()

    def _run(self, row):
        import asyncio
        event = self.cancelled[row['jobId']]
        try:
            work = self.work_store(row)
            frozen = work.load(row['draftId'])
            expected = {key: row[key] for key in ('draftId', 'inputRevision', 'inputSourceSha256', 'parameters')}
            actual_params = {key: frozen.get(key) for key in ('name', 'type', 'route', 'params', 'dynamics', 'aiSpec')}
            source = work.draft_dir(frozen['id']) / 'source.blend'
            if (canonical_sha(expected) != row['inputSha256'] or actual_params != row['parameters']
                    or (_sha(source) if source.is_file() else None) != row['inputSourceSha256']):
                raise ModelingError(409, 'Frozen job inputs changed; generation refused')
            if event.is_set():
                raise ModelingError(409, 'Cancelled before execution')
            row.update(status='RUNNING', startedAt=_now(), cleanupConfirmed=False)
            self.save(row)
            with self.store.transaction():
                draft = self.store.load(row['draftId'])
                draft.update(status='validating', job=row)
                self.store.save(draft)
            if frozen['route'] == 'ai':
                mode, extra = asyncio.run(self.prepare_ai(work, frozen, event))
            else:
                mode, extra = ('parametric' if frozen['route'] == 'parametric' else 'inspect'), {}
            if event.is_set():
                raise ModelingError(409, 'Cancelled before Blender execution')
            report = run_blender_job(mode, frozen, work, {**(extra or {}), '_cancel': event})
            if frozen['route'] == 'ai':
                fetch = [s for s in frozen.get('aiPlan', []) if s.get('op') == 'fetch_external']
                executed = report.get('aiPlan') or []
                frozen['aiPlan'] = fetch + executed
                for index, step in enumerate(frozen['aiPlan'], 1):
                    step['index'] = index
                if report.get('sourceInfo'):
                    frozen['sourceInfo'] = report['sourceInfo']
            if event.is_set():
                raise ModelingError(409, 'Cancelled after Blender execution; results not accepted')
            validation = validate_report(frozen, report)
            if validation.get('passed') is not True:
                raise ModelingError(422, 'Export validation failed: ' + ', '.join(c['name'] for c in validation['checks'] if not c['passed']))
            frozen['sourceSha256'] = _sha(work.draft_dir(frozen['id']) / 'source.blend')
            frozen['validation'] = validation
            build_package(work, frozen, validation)
            receipt = verify_delivery(work, frozen)
            work.save(frozen)
            row.update(status='SUCCEEDED', finishedAt=_now(), cleanupConfirmed=True,
                       outputSha256=receipt['deliverySha256'])
            with self.store.transaction():
                draft = self.store.load(row['draftId'])
                if (draft.get('job') or {}).get('jobId') != row['jobId']:
                    raise ModelingError(409, 'Draft no longer owns this generation')
                original_source = self.store.draft_dir(draft['id']) / 'source.blend'
                # GUI never edits this path; source writes go through upload CAS.
                if (_sha(original_source) if original_source.is_file() else None) != row['inputSourceSha256']:
                    raise ModelingError(409, 'Authoritative source changed during generation')
                shutil.copyfile(work.draft_dir(draft['id']) / 'source.blend', original_source)
                draft.update(status='ready_for_review', job=row, validation=validation,
                             sourceSha256=frozen['sourceSha256'], params=frozen['params'],
                             aiPlan=frozen.get('aiPlan'), sourceInfo=frozen.get('sourceInfo'),
                             generated={'jobId': row['jobId'], 'inputRevision': row['inputRevision'],
                                        'modelSha256': receipt['files']['model.glb'],
                                        'modelBytes': (work.draft_dir(draft['id']) / 'build/model.glb').stat().st_size,
                                        'packageSha256': receipt['packageSha256'],
                                        'packageBytes': (work.draft_dir(draft['id']) / 'package.zip').stat().st_size,
                                        'deliverySha256': receipt['deliverySha256'],
                                        'sourceSha256': frozen['sourceSha256']})
                draft['revision'] += 1
                self.store.save(draft)
            self.save(row)
            self.finish(row['owner'], row['operationId'], self.store.public(draft))
        except Exception as exc:
            cleanup = getattr(exc, 'cleanup_confirmed', True) is True
            row.update(status='CANCELLED' if event.is_set() and cleanup else 'FAILED',
                       finishedAt=_now(), cleanupConfirmed=cleanup,
                       error={'status': getattr(exc, 'status', 500), 'message': str(exc)[:1000]})
            self.blocked = self.blocked or not cleanup
            self.save(row)
            with self.store.transaction():
                draft = self.store.load(row['draftId'])
                if (draft.get('job') or {}).get('jobId') == row['jobId']:
                    draft.update(status='validation_failed', job=row, validation=None, generated=None)
                    draft['revision'] += 1
                    self.store.save(draft)
            self.finish(row['owner'], row['operationId'], self.store.public(draft), error=row['error'])
        finally:
            self.cancelled.pop(row['jobId'], None)

    def delivery(self, draft):
        generated = draft.get('generated') or {}
        job = self.load(generated.get('jobId', ''))
        if job['draftId'] != draft['id'] or job['status'] != 'SUCCEEDED':
            raise ModelingError(409, 'No successful generation for this draft')
        work = self.work_store(job)
        frozen = work.load(draft['id'])
        receipt = verify_delivery(work, frozen)
        if (receipt['deliverySha256'] != generated.get('deliverySha256')
                or draft.get('sourceSha256') != generated.get('sourceSha256')
                or _sha(self.store.draft_dir(draft['id']) / 'source.blend') != generated.get('sourceSha256')):
            raise ModelingError(409, 'Generated delivery identity changed')
        return work.draft_dir(draft['id']), receipt
