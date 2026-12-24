"""Durable content-build jobs over authoritative published model inputs."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import threading
import uuid

from .modeling import ModelingError, _atomic_json, _now, canonical_sha, _sha
from .modeling_platform import PlatformFailure

CONTRACT = 'aw-hil.carla-content/1'
TERMINAL = {'SUCCEEDED', 'FAILED', 'BLOCKED', 'CANCELLED', 'UNKNOWN'}


def pipeline_module():
    path = Path(__file__).resolve().parents[2] / 'tools/content_pack/pipeline.py'
    if not path.is_file():
        raise ModelingError(503, '内容包构建适配器未交付')
    spec = importlib.util.spec_from_file_location('awhil_content_pipeline', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_config():
    """Trusted local deployment configuration, never supplied by the browser."""
    configured = os.environ.get('SCENE_EDITOR_CARLA_BUILD_CONFIG')
    if not configured:
        return {}, {}
    path = Path(configured)
    if not path.is_absolute() or path.is_symlink() or path.stat().st_size > 128 * 1024:
        raise ModelingError(503, '内容包受信构建配置无效')
    document = json.loads(path.read_text(encoding='utf-8'))
    if set(document) != {'config', 'profiles'} or not isinstance(document['profiles'], dict):
        raise ModelingError(503, '构建配置必须包含固定config与各类型profile')
    return document['config'], document['profiles']


class ContentJobs:
    def __init__(self, store, operations, platform):
        self.store, self.operations, self.platform = store, operations, platform
        self.running = {}
        self.cancels = {}
        self.profile = None
        self.blocked = False
        self.slot = asyncio.Lock()
        for path in (store.root / 'content-jobs').glob('*/job.json'):
            row = json.loads(path.read_text(encoding='utf-8'))
            if row['status'] not in TERMINAL:
                self.blocked |= row['phase'] == 'ue-import-and-cook'
                row.update(status='UNKNOWN' if row['phase'] not in ('accepted', 'preflight') else 'FAILED',
                           error='服务重启，未自动重执行；按原作业核对工具或原生结果', finishedAt=_now())
                _atomic_json(path, row)
            elif row['status'] == 'UNKNOWN' and row['phase'] == 'ue-import-and-cook':
                self.blocked = True

    def path(self, job_id):
        try:
            if str(uuid.UUID(job_id)) != job_id:
                raise ValueError()
        except (ValueError, TypeError, AttributeError):
            raise ModelingError(422, '内容包作业编号无效') from None
        return self.store.root / 'content-jobs' / job_id / 'job.json'

    def get(self, job_id, owner):
        with self.store.transaction():
            path = self.path(job_id)
            if not path.is_file():
                raise ModelingError(404, '内容包作业不存在')
            row = json.loads(path.read_text(encoding='utf-8'))
            if row['owner'] != owner:
                raise ModelingError(403, '当前用户不能读取他人的构建/验收作业')
            return {k: v for k, v in row.items() if k != 'owner'}

    def save(self, row):
        _atomic_json(self.path(row['jobId']), row)

    def latest(self, draft_id, action, owner):
        rows = []
        for path in (self.store.root / 'content-jobs').glob('*/job.json'):
            row = json.loads(path.read_text(encoding='utf-8'))
            if row['draftId'] == draft_id and row['owner'] == owner and row['action'] == action:
                rows.append(row)
        if not rows:
            return None
        return {k: v for k, v in max(rows, key=lambda x: x['createdAt']).items() if k != 'owner'}

    async def preflight(self, draft, headers):
        reference = draft['assetRef']
        authoritative = await self.platform.read_asset(headers, reference)
        config, profiles = build_config()
        pipeline = pipeline_module()
        toolchain = await asyncio.to_thread(pipeline.probe_toolchain, config)
        checks = [{'code': 'published-exact-model', 'passed': True,
                   'detail': '已独立读取平台精确资产、原件、制作包、许可和设计动力学'}]
        # Keep raw machine facts, never convert mere file presence into readiness.
        checks.append({'code': 'trusted-build-profile', 'passed': bool(profiles.get(draft['type'])),
                       'detail': '已配置受信类型适配profile' if profiles.get(draft['type']) else
                                 '尚未配置与该模型匹配的UE骨架、碰撞、蓝图父类及组件映射profile'})
        for item in toolchain.get('checks', []):
            checks.append({'code': str(item.get('code', 'toolchain')), 'passed': item.get('passed') is True,
                           'detail': str(item.get('detail', '工具链未确认'))})
        if not toolchain.get('checks'):
            ready = toolchain.get('ready') is True
            checks.append({'code': 'ue-build-toolchain', 'passed': ready,
                           'detail': 'UE构建环境通过探测' if ready else 'UE编辑器/工程/UAT/匹配基础发行元数据尚未通过核查'})
        endpoint = f"/api/v1/resources/actor-assets/{reference['assetId']}/versions/{reference['version']}/carla-content"
        try:
            content = await self.platform.json_request(headers, 'GET', endpoint, contract=CONTRACT)
        except PlatformFailure as exc:
            if exc.status != 404:
                raise
            content = {'content': None, 'engineVerified': False}
            checks.append({'code': 'platform-content-deployed', 'passed': False,
                           'detail': '平台尚未部署内容包权威回执接口'})
        return authoritative, config, profiles, toolchain, checks, content

    async def status(self, draft, headers, owner):
        authoritative, config, profiles, toolchain, checks, content = await self.preflight(draft, headers)
        build = self.latest(draft['id'], 'build', owner)
        verify = self.latest(draft['id'], 'verify', owner)
        native = ((content.get('content') or {}).get('native'))
        state = 'ready_to_build' if all(c['passed'] for c in checks) else 'blocked'
        if (content.get('content') or {}).get('build'):
            state = 'built'
        for action, job in (('build', build), ('verify', verify)):
            if job:
                if job['status'] in ('QUEUED', 'RUNNING'):
                    state = 'building' if action == 'build' else 'verifying'
                elif job['status'] == 'UNKNOWN': state = 'unknown'
                elif job['status'] == 'FAILED': state = 'failed'
                elif job['status'] == 'BLOCKED': state = 'blocked'
        if content.get('engineVerified') is True:
            state = 'verified'
        return {'contract': CONTRACT, 'assetRef': draft['assetRef'],
                'target': {'carlaVersion': '1.0', 'platform': 'Win64'}, 'state': state,
                'checks': checks, 'buildJob': build, 'verificationJob': verify,
                'nativeBinding': native, 'engineVerified': content.get('engineVerified') is True,
                'productionAccepted': False, 'toolchain': toolchain,
                'writePreconditions': True, 'nativeVerifyAvailable': self.profile is not None}

    def validate_expected(self, draft, data):
        reference = draft['assetRef']
        expected = {key: reference[key] for key in ('assetId','version','sourceSha256','packageSha256')}
        if (type(data) is not dict or set(data) != {'expectedRevision','expectedAsset'} or
                type(data['expectedRevision']) is not int or data['expectedRevision'] != draft['revision'] or
                data['expectedAsset'] != expected):
            raise ModelingError(409, '接入操作须绑定当前草稿修订和已独立读回的精确资产摘要，请刷新状态后重试')

    async def submit(self, draft, headers, owner, action, operation_id):
        if not isinstance(operation_id, str) or not 1 <= len(operation_id) <= 128 or not operation_id.isascii():
            raise ModelingError(428, '内容管线操作必须携带稳定 Idempotency-Key')
        op, fresh = self.operations.begin(owner, operation_id, 'content-' + action,
                                          {'draftId': draft['id'], 'revision': draft['revision'], 'assetRef': draft['assetRef']})
        if not fresh:
            if op['result']:
                return op['result']
            if op.get('jobId'):
                return self.get(op['jobId'], owner)
            raise ModelingError(409, '原构建作业结果未知，禁止重新执行', outcome_unknown=True)
        if self.blocked or len(self.running) >= 8:
            message = '旧内容构建进程清理未确认，执行配额保持锁定' if self.blocked else '内容构建队列已满（最多8项）'
            self.operations.finish(owner, operation_id, None, error={'status': 503, 'message': message})
            raise ModelingError(503, message)
        previous = self.latest(draft['id'], action, owner)
        if previous and previous['status'] in ('QUEUED', 'RUNNING', 'UNKNOWN'):
            self.operations.finish(owner, operation_id, None, error={'status':409, 'message':'同一资产有在途或结果未知作业'})
            raise ModelingError(409, '该精确资产仍有在途或结果未知作业，请只读核对', outcome_unknown=True)
        job_id = str(uuid.uuid4())
        row = {'jobId': job_id, 'draftId': draft['id'], 'assetRef': deepcopy(draft['assetRef']),
               'action': action, 'owner': owner, 'operationId': operation_id,
               'status': 'QUEUED', 'phase': 'accepted', 'checks': [], 'error': None,
               'createdAt': _now(), 'result': None, 'engineVerified': False, 'productionAccepted': False}
        self.save(row)
        op['jobId'] = job_id
        _atomic_json(self.operations.operation_path(owner, operation_id), op)
        self.cancels[job_id] = threading.Event()
        task = asyncio.create_task(self._run(row, deepcopy(draft), dict(headers)))
        self.running[job_id] = task
        def complete(done):
            self.running.pop(job_id, None)
            self.cancels.pop(job_id, None)
            if not done.cancelled(): done.exception()
        task.add_done_callback(complete)
        return {k: v for k, v in row.items() if k != 'owner'}

    def validate_qualify_request(self, draft, data):
        if self.profile is None:
            raise ModelingError(503, '原生资格执行器尚未配入唯一simulation-runtime写者；禁止编辑器直连CARLA')

    async def cancel(self, job_id, owner):
        row = self.get(job_id, owner)
        event = self.cancels.get(job_id)
        if row['status'] not in TERMINAL and event:
            event.set()
        return {**row, 'cancelRequested': bool(event)}

    async def _run(self, row, draft, headers):
        async with self.slot:
            cancelled = self.cancels[row['jobId']]
            try:
                row.update(status='RUNNING', phase='preflight', startedAt=_now())
                self.save(row)
                authoritative, config, profiles, toolchain, checks, content = await self.preflight(draft, headers)
                row['checks'] = checks
                if cancelled.is_set():
                    row.update(status='CANCELLED', error='作业在任何工具/原生写入前取消')
                    return
                if row['action'] == 'verify':
                    if not (content.get('content') or {}).get('build'):
                        row.update(status='BLOCKED', phase='awaiting-cooked-pack', error='尚无平台登记并核验的Cook内容包，未调用CARLA挂载')
                        return
                    endpoint = f"/api/v1/resources/actor-assets/{draft['assetRef']['assetId']}/versions/{draft['assetRef']['version']}/carla-content/qualify"
                    row.update(phase='runtime-qualification'); self.save(row)
                    result = await self.platform.json_request(headers, 'POST', endpoint, payload={'operationId': row['operationId']},
                        contract=CONTRACT, writing=True, operation_id=row['operationId'])
                    row.update(result=result, status='SUCCEEDED' if result.get('engineVerified') is True else 'BLOCKED',
                               error=None if result.get('engineVerified') is True else '原生证据尚未全部通过，未设置engineVerified')
                    return
                pipeline = pipeline_module()
                folder = self.path(row['jobId']).parent
                package = folder / 'model-package.zip'
                reference = draft['assetRef']
                raw, _ = await self.platform.request(headers, 'GET',
                    f"/api/v1/resources/actor-assets/{reference['assetId']}/versions/{reference['version']}/bundles/{reference['packageSha256']}", limit=256 * 1024 * 1024)
                package.write_bytes(raw)
                if _sha(package) != reference['packageSha256']:
                    raise ModelingError(409, '平台交付包下载摘要不一致')
                row.update(phase='asset-and-toolchain-validation'); self.save(row)
                plan = await asyncio.to_thread(pipeline.plan_build, package, None, profiles.get(draft['type'], {}), config, folder / 'build')
                row['result'] = {'plan': plan}
                if plan.get('status') not in ('READY', 'ready', 'PLANNED', 'planned') or plan.get('blockedReasons'):
                    row.update(status='BLOCKED', phase='build-blocked', error='构建输入或工具链缺项，未执行UE/Cook')
                    return
                if cancelled.is_set():
                    row.update(status='CANCELLED', error='UE构建执行前已取消'); return
                row.update(phase='ue-import-and-cook'); self.save(row)
                plan_path = Path(plan.get('planPath') or folder / 'build/plan.json')
                result = await asyncio.to_thread(pipeline.execute_build, plan_path, cancelled)
                row.update(result=result, status=str(result.get('status', 'UNKNOWN')).upper())
                self.blocked |= row['status'] == 'UNKNOWN'
                if row['status'] != 'SUCCEEDED':
                    row['error'] = str(result.get('error') or 'UE/Cook未完成，保留阶段日志')[:1000]
                    return
                output = result.get('result') or result
                archive = Path(output['packArchive'])
                archive_sha = _sha(archive)
                if archive_sha != output['packArchiveSha256']:
                    raise ModelingError(409, 'Cook输出包摘要发生变化')
                row.update(phase='authoritative-registration'); self.save(row)
                uploaded = await self.platform.json_request(headers, 'POST', '/api/v1/resources/actor-assets/carla-content/archives/' + archive_sha,
                    raw=archive.read_bytes(), mime='application/gzip', contract=CONTRACT, writing=True, operation_id=row['operationId'])
                if uploaded['archiveSha256'] != archive_sha or uploaded['storageVerified'] is not True:
                    raise ModelingError(409, '平台编译包独立落盘回执不符')
                build = {'schemaVersion': 'aw-hil.carla-content-build/1', 'assetRef': reference,
                         'pack': {'name': output['packName'], 'version': output['packVersion'],
                                  'archiveSha256': archive_sha, 'manifestSha256': output['manifestSha256'],
                                  'targetCarlaVersion': '1.0', 'targetPlatform': 'Win64',
                                  'baseRelease': output['baseRelease'], 'blueprintIds': output['expectedBlueprintIds']},
                         'ueReadback': {'passed': True, 'sha256': output['ueReadbackSha256']},
                         'planSha256': plan['planSha256'], 'engineVerified': False, 'productionAccepted': False}
                endpoint = f"/api/v1/resources/actor-assets/{reference['assetId']}/versions/{reference['version']}/carla-content"
                await self.platform.json_request(headers, 'POST', endpoint, payload={'build': build}, contract=CONTRACT,
                                                 writing=True, operation_id=row['operationId'])
                back = await self.platform.json_request(headers, 'GET', endpoint, contract=CONTRACT)
                if back['content']['build'] != build:
                    raise ModelingError(409, '平台精确资产内容包读回不一致')
                row.update(status='SUCCEEDED', phase='built', result=back)
            except PlatformFailure as exc:
                row.update(status='UNKNOWN' if exc.outcome_unknown else 'FAILED', error=str(exc)[:1000])
            except Exception as exc:
                row.update(status='UNKNOWN' if row['phase'] in ('ue-import-and-cook', 'authoritative-registration', 'runtime-qualification') else 'FAILED',
                           error=str(exc)[:1000])
            finally:
                if row['status'] not in TERMINAL: row['status'] = 'UNKNOWN'
                row['finishedAt'] = _now()
                self.save(row)
                if row['status'] != 'UNKNOWN':
                    error = None if row['status'] == 'SUCCEEDED' else {
                        'status': 409, 'message': row.get('error') or '内容构建阶段未通过'}
                    self.operations.finish(row['owner'], row['operationId'],
                        {k: v for k, v in row.items() if k != 'owner'}, error=error)
