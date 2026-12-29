"""The task owner commits draft-only candidate bindings through its existing store."""
from copy import deepcopy

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from .execution_preflight import content_hash

CONTRACT = 'aw-hil.modeling-task-binding/1'


class ModelingCandidateCommand:
    def __init__(self, provider, read_document):
        self._provider = provider
        self._read_document = read_document

    def bind(self, task_id, body, actor):
        if not actor.get('id') or actor.get('role') != 'operator':
            raise HTTPException(403, '建模任务绑定需要编辑权限')
        platform = self._provider()
        task = platform.test_tasks.get(task_id)
        if not task:
            raise HTTPException(404, '测试任务不存在')
        operation, fingerprint = body['operationId'], content_hash(body)
        previous = task.get('modelingCandidateBinding')
        if previous and previous.get('operationId') == operation:
            if previous.get('fingerprint') != fingerprint or previous.get('ownerId') != actor['id']:
                raise HTTPException(409, '操作号已绑定其他输入或用户')
            return platform.ok(platform._task_view(task))
        if (task.get('status') != 'draft' or task.get('runIds') or task.get('runSnapshotHashes')
                or platform._task_derived_status(task) != 'draft'):
            raise HTTPException(409, '只允许绑定尚未执行的草稿任务，旧任务禁止改写')
        if task.get('updatedAt') != body['expectedUpdatedAt']:
            raise HTTPException(409, '任务已变更，请刷新后核对')
        scenario, version = platform._resolve_scenario_version(body['scenarioVersionId'])
        if content_hash(version['snapshot']) != body['expectedSceneHash']:
            raise HTTPException(409, '场景版本摘要不符')
        document = self._read_document(version['snapshot'])
        if not any(a.assetId == body['assetId'] and a.assetVersion == body['assetVersion'] for a in document.actors):
            raise HTTPException(409, '场景版本未引用该精确建模资产')
        if scenario.get('projectId') not in (None, task.get('projectId')):
            raise HTTPException(409, '场景与任务项目归属不一致')
        record = deepcopy(task)
        record['scenarioVersionId'] = version['id']
        record['modelingCandidateBinding'] = {'operationId': operation, 'fingerprint': fingerprint,
            'ownerId': actor['id'], 'assetId': body['assetId'], 'assetVersion': body['assetVersion'], 'executable': False}
        return self._publish(platform, task_id, task, record, version, actor, operation)

    @staticmethod
    def _publish(platform, task_id, task, record, version, actor, operation):
        writing = False
        try:
            record['frozenInputs'] = platform._freeze_task_inputs(record)
            record['frozenInputs'].update(sceneHash=content_hash(version['snapshot']),
                algorithmHash=(task.get('frozenInputs') or {}).get('algorithmHash'))
            record['frozenInputsHash'] = content_hash(record['frozenInputs'])
            record['updatedAt'] = platform._now()
            platform._audit(actor, 'modeling-bind-admit', 'test-task', task_id, operation, required=True)
            writing = True
            platform.management_store.save('test-tasks', record)
        except Exception:
            return JSONResponse(status_code=503, content={'code': 503, 'contract': CONTRACT,
                'message': '建模任务冻结或存储未确认，请按原操作号只读核对', 'outcomeUnknown': writing, 'data': None})
        platform.test_tasks[task_id] = record
        return platform.ok(platform._task_view(record))
