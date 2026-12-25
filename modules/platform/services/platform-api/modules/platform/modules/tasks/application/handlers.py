"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations

def bind__freeze_authoring_plan(_runtime):
    def _freeze_authoring_plan(scene, frozen=None):
        from modules.platform.modules.tasks.domain.authoring_execution import freeze_authoring_plan, verify_frozen_plan
        from modules.platform.modules.scenarios.api.ports import standard_scene_files as _port_scenarios_standard_scene_files
        StandardSceneFiles = _port_scenarios_standard_scene_files.StandardSceneFiles
        sources = StandardSceneFiles(_runtime.scenario_storage.data_dir / 'source-files')
        try:
            if frozen is not None:
                return verify_frozen_plan(scene, frozen, _runtime._actor_asset_registry, sources, _runtime.resources)
            return freeze_authoring_plan(scene, _runtime._actor_asset_registry, sources, _runtime.resources)
        except (_runtime.AssetError, FileNotFoundError, OSError) as exc:
            raise ValueError('authoring_closure：' + str(exc)) from exc
    return _freeze_authoring_plan


def bind__authoring_inputs(_runtime):
    def _authoring_inputs(record):
        from modules.platform.modules.tasks.domain.authoring_execution import load_road
        from modules.platform.modules.scenarios.api.ports import standard_scene_files as _port_scenarios_standard_scene_files
        StandardSceneFiles = _port_scenarios_standard_scene_files.StandardSceneFiles
        binding = record['executionBinding']
        plan = _runtime._freeze_authoring_plan(binding['scene'], binding['authoringPlan'])
        return (plan, load_road(plan, StandardSceneFiles(_runtime.scenario_storage.data_dir / 'source-files')))
    return _authoring_inputs


def bind__submit_test_task(_runtime):
    async def _submit_test_task(task: dict) -> dict:
        """Bind the task before allowing the existing explicit gateway Run flow."""
        if _runtime.is_fleet(task):
            raise _runtime.HTTPException(409, '请从算法与云控显式操作四车 Run，禁止隐式重发')
        record = _runtime.manager.run_record
        if not record or record.get('taskId') != task['id'] or record['state'] != 'READY':
            if 'mode' in (task.get('executionConfig') or {}):
                raise _runtime.HTTPException(409, '请先在仿真工作台预检并显式初始化本任务的 Run')
            record = await _runtime.manager.create_run({'taskId': task['id']})
        if record['state'] != 'READY':
            checks = record.get('precheck') or {}
            failed = [check['name'] for check in checks.get('checks', []) if not check['passed']]
            detail = '; '.join(failed) or record['state']
            raise _runtime.HTTPException(400, f'CARLA Run requires explicit initialization ({detail}).')
        record = await _runtime.manager.start_run({'versionId': task['scenarioVersionId'], 'algorithmVersionId': task.get('algorithmVersionId')})
        if record.get('taskLinkError') or record.get('snapshotArchiveError'):
            raise _runtime.HTTPException(409, record.get('taskLinkError') or record['snapshotArchiveError'])
        return record
    return _submit_test_task


def bind__normalize_plan_cases_or_err(_runtime):
    def _normalize_plan_cases_or_err(cases):
        normalized, issues = _runtime.business_loop.normalize_plan_cases(cases)
        for i, case in enumerate(normalized):
            for rid in case.get('requirementIds') or []:
                if rid not in _runtime.requirements:
                    issues.append(f'cases[{i}].requirementIds: requirement {rid} not found')
        return (normalized, issues)
    return _normalize_plan_cases_or_err


def bind__create_test_task_record(_runtime):
    async def _create_test_task_record(actor, body: _runtime.TestTaskCreate):
        """Create one task (single or fleet); returns the record or an err response."""
        if not body.projectId or body.projectId not in _runtime.projects:
            return _runtime.err(400, f'projectId: project {body.projectId} not found')
        if _runtime.projects[body.projectId].get('status') == 'archived':
            return _runtime.err(400, 'projectId: project is archived')
        if not body.scenarioVersionId:
            return _runtime.err(400, 'scenarioVersionId: required')
        cfg = body.executionConfig or {}
        if _runtime._has_cloud_markers(cfg):
            if cfg.get('mode') != 'multi-vut' or 'cloudControl' not in cfg or 'bsm' not in cfg:
                return _runtime.err(400, '四车云控任务须同时声明 mode=multi-vut、cloudControl 与 bsm，并按 V1-V4 逐车绑定动力学档案；请在云控入口创建')
            if body.algorithmVersionId or body.testPlanId or body.evaluationConfig:
                return _runtime.err(400, '四车任务使用固定协同策略和核验规则，不可混用单车算法或计划')
            try:
                binding = _runtime.binding_from_config(cfg)
                blueprints = dict(zip(('V1', 'V2', 'V3', 'V4'), (cfg.get('cloudControl') or {}).get('blueprints') or []))
                dynamics = {'binding': binding, 'resources': _runtime.freeze_binding_resources(binding, _runtime.resources, blueprints)}
            except ValueError as exc:
                return _runtime.err(400, f'executionConfig.dynamicsBinding: {exc}')
            cfg = {**_runtime.copy.deepcopy(cfg), 'dynamicsBinding': binding}
            now = _runtime._now()
            rec = {'id': str(_runtime.uuid.uuid4()), 'name': (body.name or '').strip() or '四车协同调度', 'projectId': body.projectId, 'scenarioVersionId': body.scenarioVersionId, 'algorithmVersionId': None, 'testPlanId': None, 'executionConfig': cfg, 'evaluationConfig': {'id': 'aw-hil.fleet-evaluation/1'}, 'status': 'draft', 'runIds': [], 'createdAt': now, 'updatedAt': now}
            rec['frozenInputs'] = {'fleetSnapshot': await _runtime.fleet_runs.freeze(rec, dynamics)}
            rec['frozenInputsHash'] = _runtime.content_hash(rec['frozenInputs'])
            if _runtime.projects.get(body.projectId, {}).get('status') in (None, 'archived'):
                return _runtime.err(409, '项目状态已变化', status=409)
            _runtime.test_tasks[rec['id']] = rec
            _runtime._mgmt_persist('test-tasks', rec['id'], None)
            _runtime._audit(actor, 'create', 'test-task', rec['id'], rec['name'])
            return rec
        result = _runtime._build_single_test_task_record(body)
        if isinstance(result, _runtime.JSONResponse):
            return result
        _runtime.test_tasks[result['id']] = result
        _runtime._mgmt_persist('test-tasks', result['id'], None)
        _runtime._audit(actor, 'create', 'test-task', result['id'], result['name'])
        return result
    return _create_test_task_record


def bind__build_single_test_task_record(_runtime):
    def _build_single_test_task_record(body, existing=None):
        """Validate + freeze one single-vehicle task record (create or draft edit).
    
        Shared by POST and PUT so an edited draft is held to exactly the create
        contract: formal configs must bind dynamics profiles (Chinese error),
        scenario/algorithm/plan/dynamics versions must still resolve, and the
        frozen inputs are rebuilt from the new configuration. ``existing``
        preserves id/createdAt/runIds for an edit; nothing is stored here.
        """
        if not body.projectId or body.projectId not in _runtime.projects:
            return _runtime.err(400, f'projectId: project {body.projectId} not found')
        if _runtime.projects[body.projectId].get('status') == 'archived':
            return _runtime.err(400, 'projectId: project is archived')
        if not body.scenarioVersionId:
            return _runtime.err(400, 'scenarioVersionId: required')
        try:
            _, scene_version = _runtime._resolve_scenario_version(body.scenarioVersionId)
        except _runtime.HTTPException:
            return _runtime.err(400, f'scenarioVersionId: version {body.scenarioVersionId} not found')
        algorithm, algorithm_ref, algorithm_hash = (None, body.algorithmVersionId or None, None)
        if body.algorithmVersionId:
            try:
                algorithm, version = _runtime._resolve_algorithm_version(body.algorithmVersionId)
                algorithm_ref = f"{algorithm['id']}@v{version}"
                algorithm_hash = _runtime.algorithm_binding(algorithm)['snapshotHash']
            except _runtime.HTTPException as exc:
                return _runtime.err(400, f'algorithmVersionId: {exc.detail}')
            except (ValueError, TypeError) as exc:
                return _runtime.err(400, f'algorithmVersionId: {exc}')
        if body.testPlanId and body.testPlanId not in _runtime.test_plans:
            return _runtime.err(400, f'testPlanId: test plan {body.testPlanId} not found')
        exec_cfg = _runtime.copy.deepcopy(body.executionConfig or {})
        from modules.platform.modules.tasks.domain.authoring_execution import is_authoring
        issues = _runtime._validate_execution_config(exec_cfg, authoring=is_authoring(scene_version.get('snapshot')))
        try:
            _runtime.emergency_stop.validate_task(exec_cfg, algorithm if algorithm_ref else None, scene_version.get('snapshot') or {})
            if 'brakeTest' in exec_cfg:
                original = exec_cfg['brakeTest']['baselineRunId']
                if original:
                    base_task = _runtime._task_for_run(original)
                    if not base_task or base_task['projectId'] != body.projectId or (not (base_task.get('executionConfig') or {}).get('brakeTest')) or (not _runtime._task_replay_result(base_task, original)):
                        raise ValueError('复测需要同项目已归档的基准制动 Run')
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            issues.append(str(exc))
        if issues:
            return _runtime.err(400, '; '.join(issues))
        if 'trafficPlan' in exec_cfg:
            scene = scene_version.get('snapshot') or {}
            if not algorithm_ref or not _runtime.is_native(scene) or (not scene['map'].get('opendriveSha256')):
                return _runtime.err(400, 'executionConfig.trafficPlan: 需原生场景、地图摘要及算法版本')
        if 'sensorOverrides' in exec_cfg:
            try:
                from modules.platform.modules.resource_library.contracts.sensor_override_contract import validate_overrides
                exec_cfg['sensorOverrides'] = validate_overrides(exec_cfg['sensorOverrides'])
            except ValueError as exc:
                return _runtime.err(400, f'executionConfig.sensorOverrides: {exc}')
        if 'faults' in exec_cfg:
            if not algorithm_ref or not _runtime.is_sensor_rest(algorithm):
                return _runtime.err(400, 'executionConfig.faults: 需要绑定原生传感器 REST 算法')
            try:
                _runtime.validate_fault_plan(exec_cfg['faults'], algorithm['params']['sensors'])
            except (ValueError, KeyError, TypeError) as exc:
                return _runtime.err(400, f'executionConfig.faults: {exc}')
        if body.evaluationConfig is not None and (not isinstance(body.evaluationConfig, dict)):
            return _runtime.err(400, 'evaluationConfig: must be an object')
        binding = _runtime.binding_from_config(exec_cfg, required=False)
        if binding is not None:
            exec_cfg['dynamicsBinding'] = binding
        now = _runtime._now()
        rec = _runtime.copy.deepcopy(existing) if existing else {}
        rec.update({'id': existing['id'] if existing else str(_runtime.uuid.uuid4()), 'projectId': body.projectId, 'name': (body.name or '').strip() or 'Untitled Test Task', 'scenarioVersionId': body.scenarioVersionId, 'algorithmVersionId': algorithm_ref, 'testPlanId': body.testPlanId or None, 'executionConfig': exec_cfg, 'evaluationConfig': _runtime.copy.deepcopy(body.evaluationConfig or {}), 'status': 'draft', 'runIds': list(existing.get('runIds') or []) if existing else [], 'createdAt': existing.get('createdAt') or now if existing else now, 'updatedAt': now})
        if existing and (not rec['runIds']):
            rec.pop('runSnapshotHashes', None)
        try:
            rec['frozenInputs'] = _runtime._freeze_task_inputs(rec)
            rec['frozenInputs'].update(sceneHash=_runtime.content_hash(scene_version['snapshot']), algorithmHash=algorithm_hash)
            rec['frozenInputsHash'] = _runtime.content_hash(rec['frozenInputs'])
        except (ValueError, TypeError, KeyError) as exc:
            return _runtime.err(400, f'任务配置无效：{exc}')
        return rec
    return _build_single_test_task_record


