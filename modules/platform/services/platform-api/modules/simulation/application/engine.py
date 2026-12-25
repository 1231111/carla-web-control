"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations

def bind_EngineManager(_runtime):
    class EngineManager:
    
        def __init__(self):
            self.status = 'idle'
            self.run_id: Optional[str] = None
            self.run_config: dict = {}
            self.started_at: Optional[str] = None
            self.lock = _runtime.asyncio.Lock()
            self.run_record: Optional[dict] = None
            self._creating_run = False
            self._gateway_executor = None
            self._gateway_archive = None
            self._gateway_action_busy = False
            self._gateway_loop_task = None
            self._lease_keepalive_task = None
            self._gateway_loop_requested_action = None
    
        async def snapshot(self) -> dict:
            record = self.run_record or {}
            execution = record.get('gatewayExecution') or {}
            confirmed = execution.get('clock')
            phase = execution.get('confirmedPhase') or record.get('state')
            unknown = record.get('gatewayOutcomeUnknown') is True
            if unknown:
                reason = f'Last confirmed phase is {phase}. Reconcile the gateway receipt before continuing.'
            elif confirmed:
                reason = f"Frame and time are from the gateway's last confirmed {phase} receipt."
            else:
                reason = 'No native Run frame has been confirmed.'
            return {'runId': record.get('runId'), 'source': 'carla-gateway', 'status': 'unknown' if unknown else record['state'].lower() if confirmed else 'unavailable', 'frameId': confirmed.get('frame') if confirmed else None, 'simulationTime': confirmed.get('simulationTime') if confirmed else None, 'ego': None, 'npcs': [], 'events': [], 'collisions': None, 'nearMisses': None, 'executionReady': False, 'reason': reason}
    
        @staticmethod
        def _guard_gateway_execution(record, action):
            if record and record.get('executionTarget') == 'carla-gateway':
                raise _runtime.HTTPException(409, f'executionTarget carla-gateway cannot {action}: use an enabled explicit gateway lifecycle action; no fallback is allowed')
    
        async def execution_preflight(self, cfg, *, bound=None):
            if bound is None:
                cfg = _runtime._task_run_config(cfg)
    
            async def resolve_authoring(scene):
                task = _runtime.test_tasks.get(cfg.get('taskId'))
                frozen = (task or {}).get('frozenInputs')
                if frozen is not None:
                    if 'authoringPlan' not in frozen or _runtime.content_hash(frozen) != task.get('frozenInputsHash'):
                        raise ValueError('任务缺少完整冻结制作计划或摘要不符，请重新登记任务')
                    return await _runtime.asyncio.to_thread(_runtime._freeze_authoring_plan, scene, frozen['authoringPlan'])
                return await _runtime.asyncio.to_thread(_runtime._freeze_authoring_plan, scene)
            report = await _runtime.execution_preflight(cfg, resolve_scene=self._resolve_binding, resolve_algorithm=lambda reference: _runtime._resolve_algorithm_version(reference)[0], gateway=_runtime.gateway_client, bound=bound, transport_enabled=_runtime.gateway_execution_enabled(), resolve_authoring=resolve_authoring)
            binding = report['binding']
            try:
                if bound is not None:
                    _runtime.simulation_snapshot.verify_run(self.run_record, enforce_dynamics_binding=True)
                else:
                    task = _runtime.test_tasks.get(cfg.get('taskId'))
                    if task and ('frozenInputs' in task or 'frozenInputsHash' in task):
                        inputs = task['frozenInputs']
                        if _runtime.content_hash(inputs) != task['frozenInputsHash'] or inputs['task'] != _runtime.simulation_snapshot.task_configuration(task):
                            raise ValueError('saved task configuration hash mismatch')
                        for key in ('scene', 'algorithm'):
                            if inputs[key + 'Hash'] != (binding.get(key) or {}).get('snapshotHash'):
                                raise ValueError(f'{key}: task version unavailable or its content changed')
                    else:
                        inputs = _runtime._freeze_task_inputs(task or {}, cfg if task is None else None)
                    snapshot = _runtime.simulation_snapshot.build_snapshot(binding, cfg, task, inputs['resources'], inputs['evaluation'])
                    binding['simulationSnapshot'] = snapshot
                    _runtime.simulation_snapshot.check_execution(snapshot, binding)
                check = {'passed': True, 'detail': '配置版本及摘要一致，尚未应用到引擎'}
            except (ValueError, KeyError, TypeError) as exc:
                check = {'passed': False, 'detail': str(exc)}
            report['checks'].append({'name': 'simulation_snapshot', **check})
            return report
    
        def restore_gateway_checkpoint(self):
            if self.run_record is None:
                self.run_record = _runtime.gateway_recovery.load(_runtime.replay_store)
    
        def _gateway_adapter(self):
            if self._gateway_executor is None:
                self._gateway_executor = _runtime.GatewayExecutionAdapter(_runtime.gateway_client, checkpoint=lambda record: _runtime.gateway_recovery.checkpoint(_runtime.replay_store, record), authoring_inputs=_runtime._authoring_inputs)
            return self._gateway_executor
    
        async def _gateway_confirmed(self, record, result):
            committed = _runtime.asyncio.create_task(self._apply_gateway_confirmation(record, result))
            try:
                confirmed = await _runtime.asyncio.shield(committed)
                if result.get('action') not in ('advance', 'step'):
                    with _runtime._brake_stage(result, 'checkpointMs'):
                        _runtime.gateway_recovery.checkpoint(_runtime.replay_store, record)
                return confirmed
            except _runtime.asyncio.CancelledError:
                await committed
                raise
    
        async def _apply_gateway_confirmation(self, record, result):
            from modules.platform.modules.tasks.api.ports import authoring_execution as _port_tasks_authoring_execution
            active_identity = _port_tasks_authoring_execution.active_identity
            record_evidence = _port_tasks_authoring_execution.record_evidence
            action = result.get('action')
            state = record['gatewayExecution']
            if action == 'release':
                state['released'] = True
                if record.get('failureReport'):
                    record['failureReport']['leaseReleased'] = True
                    _runtime._sync_task_failure(record)
            if not action or (state.get('recoveryOnly') and action != 'stop'):
                return record
            receipt = result.get('receipt') or {}
            evidence = receipt.get('result') or {}
            if action == 'initialize' and _runtime.emergency_stop.plan(record.get('simulationSnapshot')):
                record['emergencyStopPreparation'] = _runtime.copy.deepcopy(evidence.get('emergencyStopPreparation'))
            if action in {'step', 'advance'}:
                source = active_identity(record)['source']
                record['bodyVelocityAngle'] = _runtime.body_velocity_angle(evidence.get('recordedFrame'), evidence, source.get('egoId'))
                if evidence.get('collisionStopRequired') is True:
                    record['collisionStopRequired'] = True
                algorithm = ((record.get('executionBinding') or {}).get('algorithm') or {}).get('snapshot')
                sensor_rest = _runtime.is_sensor_rest(algorithm)
                archive = self._gateway_archive
                decision = None
                if sensor_rest:
                    step = evidence.get('algorithmStep')
                    clock = evidence['frame']
                    previous = record.get('lastSensorAlgorithmDecision')
                    try:
                        gateway = active_identity(record)
                        sensors = _runtime.sensor_rest_sensors(gateway, algorithm['params']['sensors'])
                        measurement = evidence.get('recordedFrame')
                        previous_clock = result.get('previousClock')
                        if not previous_clock or set(sensors) != set(algorithm['params']['sensors']):
                            raise ValueError('sensor REST: receipt clock or binding is incomplete')
                        _runtime.validate_recorded_frame(measurement, {'frame': clock, 'simulationTime': evidence['simulationTime']}, gateway['source']['egoId'])
                        fault = ((record.get('simulationSnapshot') or {}).get('components') or {}).get('faults') or {}
                        bound_hash = record['gatewayExecution'].get('sensorFaultHash')
                        archived_plan = archive.header.get('sensorFaultPlan') if archive is not None else None
                        if archived_plan != fault.get('value') or bound_hash != (fault['sha256'] if fault.get('value') is not None else None):
                            raise ValueError('sensor fault plan differs from confirmed start')
                        decision = _runtime.validate_sensor_rest_step(step, measurement, sensors, first_frame=previous is None, input_clock=previous_clock, fault_plan=fault.get('value'), input_step=previous_clock['frame'] - archive.header['start']['frame'] if fault.get('value') else None)
                    except (ValueError, TypeError, KeyError):
                        _runtime.logger.warning('Invalid sensor REST step evidence for run %s', record.get('runId'), exc_info=True)
                    if decision is None:
                        record['lastSensorAlgorithmDecision'] = {'state': 'invalid-evidence', 'inputFrame': None, 'outputFrame': clock, 'reason': 'sensor REST evidence missing or inconsistent; stop the Run'}
                    else:
                        record['lastSensorAlgorithmDecision'] = {key: decision[key] for key in ('state', 'reason', 'requestId', 'fault') if key in decision}
                        record['lastSensorAlgorithmDecision'].update(inputFrame=step['observation']['frame'], outputFrame=clock)
                    record['gatewayExecution']['algorithmRuntimeConnected'] = bool(decision and decision['state'] == 'applied')
                continuous = result.get('continuousSensorLoop') is True
                wal = archive.wal if archive is not None else None
                before_checkpoints = archive.frames_written if archive is not None else 0
                if archive is not None:
                    try:
                        _runtime.checkpoint_timing.mark('dispatchAndValidation')
                        with _runtime._brake_stage(result, 'archiveMs'):
                            await _runtime.asyncio.to_thread(archive.append, receipt, include_algorithm_step=not sensor_rest or decision is not None)
                        if wal is not None and (not continuous):
                            await _runtime.asyncio.to_thread(wal.drain)
                        _runtime.checkpoint_timing.mark('resume')
                    except (OSError, ValueError, KeyError, TypeError):
                        record['replayNote'] = 'CARLA evidence capture incomplete; see replay gaps'
                        _runtime.logger.warning('CARLA evidence checkpoint failed for run %s', record.get('runId'), exc_info=True)
                if wal is not None:
                    self._wal_progress(record, archive)
                if _runtime.emergency_stop.selected(algorithm):
                    try:
                        with _runtime._brake_stage(result, 'decisionMs'):
                            if archive is None or archive.frames_written != before_checkpoints + 1:
                                raise ValueError('未确认本步归档')
                            point = _runtime.emergency_stop.decision(evidence['algorithmStep'], evidence['recordedFrame'])
                            record['brakeProgress'] = _runtime.copy.deepcopy(point)
                    except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
                        record['brakeProgress'] = {'phase': 'safe-stop', 'reason': '制动试验控制回读或归档未确认'}
                if (continuous or wal is not None) and (archive is None or archive.frames_written != before_checkpoints + 1 or (wal is not None and record['algorithmLoop']['wal']['failed'])):
                    loop = record['algorithmLoop']
                    loop['checkpointFailures'] += 1
                    reason = 'CARLA WAL write or background sync failed' if wal is not None else 'confirmed CARLA advance is missing its durable replay checkpoint'
                    loop['lastError'] = f"{loop['lastError']}; {reason}" if loop['lastError'] else reason
                    record['replayNote'] = 'CARLA replay evidence incomplete after a confirmed advance'
                if not sensor_rest:
                    step = evidence.get('algorithmStep') or {}
                    observation = step.get('observation') or {}
                    if observation.get('brakePluginPolicy'):
                        gateway_state = record['gatewayExecution']
                        gateway_state['algorithmRuntimeConnected'] = observation.get('brakePluginOutput') is not None and observation['brakePluginPolicy'].get('state') == 'ok'
                        record['lastBrakeDecision'] = {'frame': observation.get('frame'), 'policy': observation['brakePluginPolicy'], 'requested': observation.get('brakePluginOutput'), 'local': observation.get('brakingOutput'), 'applied': step.get('control')}
            if action == 'initialize':
                if record['state'] == 'CREATED':
                    self._transition(record, 'VALIDATING', 'resumed confirmed initialization')
                    self._transition(record, 'INITIALIZING', 'gateway initialization confirmed')
                self._transition(record, 'READY', 'provider confirmed authored-scene preparation and native readback' if record['executionBinding'].get('authoringPlan') is not None else 'provider confirmed existing-session initialization')
                self._start_lease_keepalive(record)
            elif action == 'start':
                self._stop_lease_keepalive()
                self.run_id = record['pendingRunId']
                record['runId'] = self.run_id
                if evidence.get('rawSensorArchiveError') in _runtime.RAW_SENSOR_ERRORS:
                    record['rawSensorArchiveError'] = evidence['rawSensorArchiveError']
                try:
                    preparation = record['gatewayExecution'].get('trafficPreparation')
                    if preparation is not None:
                        evidence = {**evidence, 'trafficPreparation': _runtime.copy.deepcopy(preparation)}
                    self._gateway_archive = _runtime.CarlaRunArchive(_runtime.replay_store, record, evidence)
                    if 'simulationSnapshot' in record:
                        await _runtime.asyncio.to_thread(self._gateway_archive.prepare_snapshot)
                except (TypeError, ValueError, KeyError, OSError):
                    self._gateway_archive = None
                    record['replayNote'] = 'CARLA recording could not be bound to the confirmed start'
                    if 'simulationSnapshot' in record:
                        record['snapshotArchiveError'] = '运行快照归档失败，禁止继续推进，请停止并核对运行记录'
                    _runtime.logger.warning('CARLA archive setup failed for run %s', self.run_id, exc_info=True)
                self.started_at = _runtime._now()
                self.status = 'running'
                self._transition(record, 'RUNNING', 'provider confirmed explicit external-step start; no automatic algorithm loop')
                try:
                    _runtime._record_task_start(record)
                except _runtime.HTTPException:
                    record['taskLinkError'] = '已确认启动，任务关联持久化失败，请停止并核对运行记录'
                    _runtime.logger.exception('Could not persist task for confirmed Run %s', self.run_id)
            elif action == 'pause':
                self.status = 'paused'
                self._transition(record, 'PAUSED', 'provider confirmed pause')
                archive = self._gateway_archive
                if archive is not None and archive.wal is not None:
                    try:
                        await _runtime.asyncio.to_thread(archive.wal.drain)
                    except (OSError, ValueError):
                        self._wal_failure(record, 'CARLA WAL sync failed at pause')
                        self._gateway_loop_requested_action = 'stop'
                    finally:
                        self._wal_progress(record, archive)
            elif action == 'resume':
                self.status = 'running'
                self._transition(record, 'RUNNING', 'provider confirmed resume')
            elif action == 'stop':
                self._stop_lease_keepalive()
                if record.get('failureReport'):
                    record['failureReport']['recoveryStatus'] = 'restored'
                    record['failureReport']['recoveryRequired'] = False
                    _runtime._sync_task_failure(record)
                _runtime.checkpoint_timing.mark_stop('gatewayStop')
                record['gatewayExecution']['algorithmRuntimeConnected'] = False
                if record['state'] in ('STOPPED', 'COMPLETED') or result.get('idempotent'):
                    return record
                termination = _runtime.emergency_stop.termination(record, self._gateway_loop_requested_action == 'stop')
                if record['state'] not in ('STOPPING', 'FAILED'):
                    self._transition(record, 'STOPPING', 'provider confirmed stop requested')
                self.status = 'stopped'
                if not termination and record['state'] != 'FAILED':
                    if record.get('failureReport') or record['gatewayExecution'].get('recoveryOnly'):
                        self._transition(record, 'FAILED', '受限安全恢复已确认，原运行失败')
                        if not record.get('failureReport'):
                            _runtime._record_task_failure(record, 'stop', record['stateReason'], restored=True)
                    else:
                        self._transition(record, 'STOPPED', 'provider confirmed stop')
                archive, self._gateway_archive = (self._gateway_archive, None)
                replay = None
                if archive is not None:
                    try:
                        with _runtime._brake_stage(result, 'archiveFinishMs'):
                            replay = await _runtime.asyncio.to_thread(archive.finish, (termination or {}).get('reason') or 'provider confirmed stop', _runtime._now(), **{'brake_termination': termination} if termination else {}, raw_sensor_archive=evidence.get('rawSensorArchive'), raw_sensor_archive_error=evidence.get('rawSensorArchiveError') or record.get('rawSensorArchiveError'), collision_evidence=evidence.get('collisionEvidence'), dynamics_receipts=(record.get('gatewayExecution') or {}).get('dynamicsReceipts'), **{'authoring_evidence': record_evidence(record, cleanup=True)} if record['executionBinding'].get('authoringPlan') is not None else {}, **{'traffic_cleanup': evidence['trafficCleanup']} if 'trafficCleanup' in evidence else {})
                    except (OSError, ValueError, KeyError, TypeError):
                        record['replayNote'] = 'CARLA replay publication failed; durable checkpoints retained'
                        if archive.wal is not None:
                            record['replayNote'] = 'CARLA WAL or publication failed; pending evidence requires reconciliation'
                            self._wal_failure(record, 'CARLA WAL sync, verification or publication failed')
                            self._wal_progress(record, archive)
                        _runtime.logger.warning('CARLA replay publication failed for run %s', record.get('runId'), exc_info=True)
                    else:
                        _runtime.checkpoint_timing.mark_stop('archiveResume')
                        if archive.wal is not None:
                            self._wal_progress(record, archive, published=replay is not None)
                        if replay is not None:
                            if termination and record['state'] != 'FAILED':
                                outcome = replay['terminalState']
                                reason = termination['reason'] or ('制动工况已完成' if outcome == 'COMPLETED' else _runtime.emergency_stop.report(replay)['reason'])
                                self._transition(record, outcome, reason)
                                if outcome == 'FAILED':
                                    _runtime._record_task_failure(record, 'brake-test', reason, restored=True)
                            recording = replay['recording']
                            if 'trafficCoverage' in recording:
                                record['trafficCoverage'] = _runtime.copy.deepcopy(recording['trafficCoverage'])
                            if 'simulationSnapshot' in replay:
                                try:
                                    with _runtime._brake_stage(result, 'indexMs'):
                                        await _runtime.asyncio.to_thread(_runtime.run_repository.ingest_single, replay, task=_runtime._task_for_run(replay['runId']))
                                except (KeyError, TypeError, ValueError, OSError):
                                    record['repositoryError'] = '统一证据索引写入失败，源归档保留，须按 Run 核验回填'
                                    _runtime.logger.exception('Run index publication failed for %s', self.run_id)
                            if 'sensorFaultCoverage' in recording:
                                record['sensorFaultCoverage'] = _runtime.copy.deepcopy(recording['sensorFaultCoverage'])
                            raw_summary = recording.get('rawSensorArchive')
                            if recording.get('rawSensorArchiveError'):
                                record['rawSensorArchiveError'] = recording['rawSensorArchiveError']
                            if raw_summary is not None:
                                record['rawSensorArchive'] = raw_summary
                                note = f"CARLA raw-sensor coverage {recording['rawSensorCoverage']}"
                            elif recording.get('rawSensorArchiveError'):
                                note = 'CARLA raw-sensor archive evidence was rejected'
                            else:
                                note = 'partial CARLA replay; raw sensors unavailable'
                            collision = recording.get('collisionEvidence')
                            if collision is not None:
                                record['collisionEvidence'] = collision
                                note += f"; {collision['sampleCount']} confirmed native collision events (sparse coverage)"
                            else:
                                note += '; collision events unavailable'
                            if recording.get('collisionEvidenceError'):
                                record['collisionEvidenceError'] = recording['collisionEvidenceError']
                            record['replayNote'] = note
                            with _runtime._brake_stage(result, 'evaluationMs'):
                                await _runtime._auto_evaluate_run(record)
                            _runtime.checkpoint_timing.mark_stop('autoEvaluate')
                        elif record.get('replayNote') is None:
                            record['replayNote'] = 'No native step evidence was received for this Run'
                if termination and replay is None and (record['state'] != 'FAILED'):
                    reason = record.get('replayNote') or termination.get('reason') or '制动工况缺少可核验的归档'
                    self._transition(record, 'FAILED', reason)
                    _runtime._record_task_failure(record, 'brake-test', reason, restored=True)
                loop = record.get('algorithmLoop') or {}
                if loop.get('checkpointFailures'):
                    record['replayNote'] = 'CARLA replay evidence incomplete after a confirmed advance; check replay gaps and coverage'
                if loop.get('state') == 'running' and loop.get('completedSteps') and (not loop.get('lastError')):
                    if archive is None or replay is None:
                        loop['lastError'] = 'confirmed stop without a published CARLA replay'
                    else:
                        try:
                            await _runtime.asyncio.to_thread(archive.verify_sensor_loop_replay, replay)
                            _runtime.checkpoint_timing.mark_stop('verifyReplay')
                        except (KeyError, TypeError, ValueError):
                            loop['lastError'] = 'incomplete CARLA replay evidence after confirmed stop'
                            _runtime.logger.warning('Incomplete sensor loop replay for Run %s', record.get('runId'), exc_info=True)
            record['executionReady'] = False
            record['gatewayOutcomeUnknown'] = False
            return record
    
        @staticmethod
        def _wal_progress(record, archive, *, published=False):
            loop = record.get('algorithmLoop')
            if loop and loop.get('archiveMode') == _runtime.WAL_MODE:
                loop['wal'] = {**archive.wal.stats(), 'published': published}
    
        @staticmethod
        def _wal_failure(record, reason):
            loop = record.get('algorithmLoop')
            if not loop:
                record['replayNote'] = reason
                return
            if not loop['checkpointFailures']:
                loop['checkpointFailures'] = 1
            loop['lastError'] = f"{loop['lastError']}; {reason}" if loop['lastError'] else reason
    
        def _start_lease_keepalive(self, record):
            self._stop_lease_keepalive()
    
            async def loop():
                while record.get('state') == 'READY' and self.run_record is record:
                    await _runtime.asyncio.sleep(10)
                    if record.get('state') != 'READY' or self._gateway_action_busy:
                        continue
                    self._gateway_action_busy = True
                    try:
                        await self._gateway_adapter().keepalive(record)
                    except _runtime.EngineGatewayError as exc:
                        reason = _runtime._gateway_error(record, exc)
                        record['gatewayOutcomeUnknown'] = bool(record['gatewayExecution']['pending'])
                        record['gatewayExecution']['recoveryOnly'] = True
                        self._transition(record, 'FAILED', reason)
                        _runtime._record_task_failure(record, 'keepalive', reason)
                        _runtime.gateway_recovery.checkpoint(_runtime.replay_store, record)
                        return
                    finally:
                        self._gateway_action_busy = False
            self._lease_keepalive_task = _runtime.asyncio.create_task(loop(), name='carla-lease-keepalive')
    
        def _stop_lease_keepalive(self):
            task, self._lease_keepalive_task = (self._lease_keepalive_task, None)
            if task is not None and task is not _runtime.asyncio.current_task():
                task.cancel()
    
        async def shutdown_wal(self):
            loop = (self.run_record or {}).get('algorithmLoop') or {}
            if loop.get('archiveMode') == _runtime.WAL_MODE:
                try:
                    await self._request_gateway_loop_action('stop')
                except _runtime.HTTPException:
                    _runtime.logger.warning('WAL shutdown could not confirm stop; no automatic retry', exc_info=True)
            archive = self._gateway_archive
            if archive is not None and archive.wal is not None:
                await _runtime.asyncio.to_thread(archive.wal.close)
    
        def _active_gateway_loop(self):
            task = self._gateway_loop_task
            return task if task is not None and (not task.done()) else None
    
        async def gateway_action(self, action, payload=None, *, record_id=None, continuous=False):
            if _runtime.local_versions.switching():
                raise _runtime.HTTPException(409, 'CARLA version switch in progress')
            owner = self._active_gateway_loop()
            if owner is not None and owner is not _runtime.asyncio.current_task():
                raise _runtime.HTTPException(409, 'the active gateway loop owns Run actions; pause or stop the loop first')
            if continuous and (owner is not _runtime.asyncio.current_task() or action != 'advance'):
                raise _runtime.HTTPException(409, 'continuous advance requires the active gateway loop')
            if self._gateway_action_busy:
                raise _runtime.HTTPException(409, 'one gateway lifecycle action is in flight; nothing was queued')
            self._gateway_action_busy = True
            try:
                return await self._gateway_action_admitted(action, payload, record_id=record_id, continuous=continuous)
            finally:
                self._gateway_action_busy = False
    
        async def _gateway_action_admitted(self, action, payload=None, *, record_id=None, continuous=False):
            record = self.run_record
            if not record or record.get('executionTarget') != 'carla-gateway' or (record_id and record_id != record['id']):
                raise _runtime.HTTPException(404, 'matching CARLA gateway Run record not found')
            if not _runtime.gateway_execution_enabled():
                self._guard_gateway_execution(record, action)
            allowed = {'initialize': {'CREATED', 'INITIALIZING'}, 'start': {'READY'}, 'pause': {'RUNNING'}, 'resume': {'PAUSED'}, 'step': {'PAUSED'}, 'advance': {'RUNNING'}, 'stop': {'READY', 'RUNNING', 'PAUSED', 'STOPPING', 'FAILED', 'STOPPED', 'COMPLETED'}}
            if action == 'stop' and record['state'] == 'INITIALIZING' and (record['executionBinding'].get('authoringPlan') is not None) and ((record.get('gatewayExecution') or {}).get('authoringAbortEvidence') is not None) and ((record.get('gatewayExecution') or {}).get('pending') is None):
                self._transition(record, 'FAILED', '制作准备未成功，原持有者仅可执行受控清理')
            if action not in allowed or record['state'] not in allowed[action]:
                raise _runtime._run_illegal(record, action, ', '.join(sorted(allowed.get(action, set()))))
            if record.get('gatewayOutcomeUnknown'):
                raise _runtime.HTTPException(409, _runtime._gateway_error(record, _runtime.GatewayOutcomeUnknown()))
            if action == 'stop' and (record.get('gatewayExecution') or {}).get('confirmedPhase') == 'STOPPED':
                return record
            if action in {'initialize', 'start'}:
                try:
                    _runtime.simulation_snapshot.verify_run(record, enforce_dynamics_binding=True)
                except ValueError as exc:
                    raise _runtime.HTTPException(409, f'simulation_snapshot: {exc}') from exc
            if record.get('taskLinkError') and action in {'step', 'advance', 'resume'}:
                raise _runtime.HTTPException(409, record['taskLinkError'])
            if record.get('snapshotArchiveError') and action in {'step', 'advance', 'resume'}:
                raise _runtime.HTTPException(409, record['snapshotArchiveError'])
            if record.get('collisionStopRequired') and action in {'step', 'advance', 'resume'}:
                raise _runtime.HTTPException(409, 'native_collision_stop_required')
            algorithm = ((record.get('executionBinding') or {}).get('algorithm') or {}).get('snapshot')
            sensor_rest = _runtime.is_sensor_rest(algorithm)
            if _runtime.emergency_stop.selected(algorithm):
                if action == 'start' and getattr(self, '_trial_admission', None) is not _runtime.asyncio.current_task():
                    raise _runtime.HTTPException(409, '请从紧急制动工况入口确认启动')
                if action in {'pause', 'resume', 'step', 'advance'} and (action != 'advance' or self._active_gateway_loop() is not _runtime.asyncio.current_task() or payload):
                    raise _runtime.HTTPException(409, '制动工况仅允许专用控制器推进或提前停止')
            archive = self._gateway_archive
            if action in {'step', 'advance', 'resume'} and archive is not None and archive.setup_failed:
                raise _runtime.HTTPException(409, 'CARLA WAL setup failed; stop required')
            if action in {'step', 'advance', 'resume'} and archive is not None and (archive.wal is not None):
                loop = record.get('algorithmLoop')
                if not loop or loop.get('checkpointFailures') or archive.wal.stats()['failed']:
                    if loop:
                        self._wal_failure(record, 'CARLA WAL failure requires a confirmed stop')
                        self._wal_progress(record, archive)
                    raise _runtime.HTTPException(409, 'CARLA WAL failure requires a confirmed stop')
            if action in {'step', 'advance'} and archive is not None and (archive.wal is not None):
                try:
                    archive.check_advance()
                except (ValueError, OSError) as exc:
                    self._wal_failure(record, 'CARLA WAL unavailable or queue full')
                    self._wal_progress(record, archive)
                    raise _runtime.HTTPException(409, 'CARLA WAL unavailable or queue full; stop required') from exc
            if sensor_rest and action in {'step', 'advance'}:
                if payload not in (None, {}):
                    raise _runtime.HTTPException(409, "bound sensor REST algorithm owns this Run's control input")
                state = (record.get('lastSensorAlgorithmDecision') or {}).get('state')
                if state in {'safe-stop', 'invalid-evidence'}:
                    raise _runtime.HTTPException(409, 'sensor REST Run requires stop after safety or evidence failure')
                state = (record.get('algorithmLoop') or {}).get('state')
                if state in {'failed', 'unknown', 'reconciled-stop-required', 'cancelled'}:
                    raise _runtime.HTTPException(409, 'sensor REST Run requires stop after a failed or interrupted loop')
            if self._creating_run:
                raise _runtime.HTTPException(409, 'Run creation/start admission is in flight')
            try:
                if action == 'initialize' and record['state'] == 'CREATED':
                    report = await self.execution_preflight({'executionTarget': 'carla-gateway'}, bound=record['executionBinding'])
                    hard = {'simulation_snapshot', 'scene_binding', 'algorithm_binding', 'algorithm_contract', 'gateway_available', 'gateway_connected', 'gateway_identity', 'gateway_clock', 'gateway_run_lifecycle'}
                    if sensor_rest:
                        hard.add('gateway_algorithm_sensors')
                    if record['executionBinding'].get('authoringPlan') is not None:
                        hard.update({'authoring_execution', 'authoring_prepare_capability'})
                    checks = {row['name']: row['passed'] for row in report['checks']}
                    if checks.get('authoring_execution') is False:
                        raise _runtime.HTTPException(409, '制作场景须先完成受控导入和引擎回读')
                    if not all((checks.get(key) is True for key in hard)):
                        raise _runtime.HTTPException(409, 'gateway initialization preflight gates failed')
                    if _runtime.emergency_stop.selected(algorithm):
                        status = await _runtime.gateway_client.execute_request('GET', '/api/engine/execution/status')
                        caps = status.get('providerCapabilities') or {}
                        if caps.get('emergencyStop60') is not True or caps.get('collisionEvidence') is not True or _runtime.algorithm_loop_limit(status) < _runtime.emergency_stop.PARAMS['maxSteps']:
                            raise _runtime.HTTPException(409, '当前网关无法执行专用制动工况或缺少碰撞取证能力')
                    if sensor_rest:
                        status = await _runtime.gateway_client.execute_request('GET', '/api/engine/execution/status')
                        capabilities = status.get('providerCapabilities') if isinstance(status, dict) else None
                        if not isinstance(capabilities, dict) or status.get('enabled') is not True or capabilities.get('sensorRestAlgorithm') is not True:
                            raise _runtime.HTTPException(409, 'the deployed CARLA gateway does not declare the sensor REST runtime')
                        record['algorithmLoopMaxSteps'] = _runtime.algorithm_loop_limit(status)
                    self._transition(record, 'VALIDATING', 'explicit gateway initialization requested')
                    self._transition(record, 'INITIALIZING', 'acquiring existing-world lease and preparing bound scene')
                adapter = self._gateway_adapter()
                if action == 'stop':
                    _runtime.checkpoint_timing.begin_stop()
                brake = record.get('brakeLoop')
                trial = action in ('advance', 'stop') and brake and (brake.get('state') == 'running') and (self._active_gateway_loop() is _runtime.asyncio.current_task())
                if not continuous and (not trial):
                    return await self._gateway_confirmed(record, await adapter.perform(record, action, payload))
                started = _runtime.perf_counter()
                with _runtime.continuous_step_connection(binding=record['gatewayExecution']['lease']['binding']) if action == 'advance' else _runtime.nullcontext():
                    result = await adapter.perform(record, action, payload, continuous=continuous)
                received = _runtime.perf_counter()
                receipt = result.get('receipt') or {}
                frame = (receipt.get('result') or {}).get('frame')
                if continuous:
                    result['continuousSensorLoop'] = True
                if trial:
                    result['brakeTimingMs'] = {'frame': frame, 'commandId': receipt.get('commandId')}
                if action == 'advance':
                    _runtime.checkpoint_timing.begin_frame(frame)
                try:
                    await self._gateway_confirmed(record, result)
                finally:
                    if action == 'advance':
                        _runtime.checkpoint_timing.end_frame()
                finished = _runtime.perf_counter()
                timing = {**result.get('adapterTimingMs', {}), 'platformConfirmationMs': round((finished - received) * 1000, 3), 'totalMs': round((finished - started) * 1000, 3)}
                if trial:
                    timing.update(result['brakeTimingMs'])
                    if action == 'stop':
                        brake['stopTimingsMs'] = timing
                    else:
                        brake['stageTimingsMs'].append(timing)
                    return record
                provider = result['receipt']['result'].get('providerTimingMs')
                if isinstance(provider, dict) and 0 < len(provider) <= 12 and all((type(key) is str and len(key) <= 40 and (type(value) in (int, float)) and (0 <= value < 2 ** 53) and _runtime.math.isfinite(value) for key, value in provider.items())):
                    timing['provider'] = {k: v for k, v in provider.items() if not k.startswith('_sa')}
                record['algorithmLoop']['stageTimingsMs'].append(timing)
                return record
            except _runtime.GatewayOutcomeUnknown as exc:
                record['gatewayOutcomeUnknown'] = True
                record['stateReason'] = _runtime._gateway_error(record, exc)
                _runtime.gateway_recovery.checkpoint(_runtime.replay_store, record)
                raise _runtime.HTTPException(409, record['stateReason']) from None
            except _runtime.EngineGatewayError as exc:
                reason = _runtime._gateway_error(record, exc)
                self._apply_collision_rejection(record)
                if record.get('gatewayExecution', {}).get('pending'):
                    record['gatewayOutcomeUnknown'] = True
                elif action in ('initialize', 'start', 'stop') and record['state'] in ('INITIALIZING', 'READY', 'RUNNING', 'PAUSED'):
                    self._stop_lease_keepalive()
                    self._transition(record, 'FAILED', str(exc))
                    _runtime._record_task_failure(record, action, exc)
                elif record['state'] == 'FAILED' and record.get('failureReport'):
                    record['failureReport']['recoveryError'] = record['gatewayError']
                    _runtime._sync_task_failure(record)
                if exc.reason != 'checkpoint_failed' and record.get('gatewayExecution'):
                    _runtime.gateway_recovery.checkpoint(_runtime.replay_store, record)
                raise _runtime.HTTPException(409, reason) from None
    
        @staticmethod
        def _apply_collision_rejection(record):
            receipt = (record.get('gatewayExecution') or {}).get('lastReceipt') or {}
            if receipt.get('status') == 'rejected' and receipt.get('code') == 'native_collision_stop_required':
                record['collisionStopRequired'] = True
    
        async def reconcile_gateway(self, record_id):
            owner = self._active_gateway_loop()
            if owner is not None and owner is not _runtime.asyncio.current_task():
                raise _runtime.HTTPException(409, 'the active gateway loop owns reconciliation; nothing was queued')
            if self._gateway_action_busy:
                raise _runtime.HTTPException(409, 'a gateway action is in flight; no reconciliation was queued')
            self._gateway_action_busy = True
            try:
                return await self._reconcile_gateway_admitted(record_id)
            finally:
                self._gateway_action_busy = False
    
        async def _reconcile_gateway_admitted(self, record_id):
            record = self.run_record
            if not record or record.get('executionTarget') != 'carla-gateway' or record['id'] != record_id:
                raise _runtime.HTTPException(404, 'CARLA gateway Run not found')
            try:
                result = await self._gateway_adapter().reconcile(record)
                state = record['gatewayExecution']
                if state.get('recoveryOnly') and record['state'] not in _runtime.RUN_TERMINAL:
                    self._stop_lease_keepalive()
                    reason = '执行已中断，对账后仅允许原持有者停止和释放'
                    self._transition(record, 'FAILED', reason)
                    _runtime._record_task_failure(record, 'reconcile', reason)
                loop = record.get('algorithmLoop')
                if result.get('action') == 'advance' and loop and (loop['state'] == 'unknown'):
                    result['continuousSensorLoop'] = True
                record['gatewayOutcomeUnknown'] = False
                return await self._gateway_confirmed(record, result)
            except _runtime.EngineGatewayError as exc:
                reason = _runtime._gateway_error(record, exc)
                state = record['gatewayExecution']
                if isinstance(exc, _runtime.GatewayRecoveryBlocked):
                    self._stop_lease_keepalive()
                    state['recoveryOnly'] = True
                    record['gatewayOutcomeUnknown'] = True
                    if record['state'] not in _runtime.RUN_TERMINAL:
                        self._transition(record, 'FAILED', reason)
                        _runtime._record_task_failure(record, 'reconcile', reason)
                    elif record.get('failureReport'):
                        record['failureReport'].update(recoveryRequired=True, leaseReleased=False, recoveryError=_runtime.copy.deepcopy(record['gatewayError']))
                        _runtime._sync_task_failure(record)
                    _runtime.gateway_recovery.checkpoint(_runtime.replay_store, record)
                elif not state.get('pending') and (not state.get('recoveryOnly')):
                    self._apply_collision_rejection(record)
                    record['gatewayOutcomeUnknown'] = False
                    if record['state'] == 'INITIALIZING':
                        self._transition(record, 'FAILED', 'gateway reconciliation confirmed rejection: ' + str(exc))
                        _runtime._record_task_failure(record, 'reconcile', reason)
                raise _runtime.HTTPException(409, reason) from None
            finally:
                loop = record.get('algorithmLoop')
                if loop and loop['state'] == 'unknown' and (not record.get('gatewayOutcomeUnknown')):
                    loop['state'] = {'STOPPED': 'stopped', 'PAUSED': 'paused'}.get(record['state'], 'reconciled-stop-required')
    
        async def release_gateway(self, record_id):
            if self._gateway_action_busy:
                raise _runtime.HTTPException(409, 'a gateway action is in flight; no release was queued')
            self._gateway_action_busy = True
            try:
                return await self._release_gateway_admitted(record_id)
            finally:
                self._gateway_action_busy = False
    
        async def _release_gateway_admitted(self, record_id):
            record = self.run_record
            if not record or record.get('executionTarget') != 'carla-gateway' or record['id'] != record_id:
                raise _runtime.HTTPException(404, 'CARLA gateway Run not found')
            leased = (record.get('gatewayExecution') or {}).get('lease') or {}
            if record.get('gatewayOutcomeUnknown'):
                raise _runtime.HTTPException(409, 'gateway_outcome_unknown: 原写入尚未核清，禁止释放，请先只读对账')
            if not leased and record.get('gatewayExecution', {}).get('released'):
                return record
            if record['state'] != 'STOPPED' and leased.get('phase') not in ('LEASED', 'STOPPED'):
                raise _runtime._run_illegal(record, 'release world lease', 'STOPPED or a confirmed uninitialized lease')
            try:
                result = await self._gateway_adapter().release(record)
                record['gatewayOutcomeUnknown'] = False
                return await self._gateway_confirmed(record, result)
            except _runtime.GatewayOutcomeUnknown as exc:
                record['gatewayOutcomeUnknown'] = True
                raise _runtime.HTTPException(409, _runtime._gateway_error(record, exc)) from None
            except _runtime.EngineGatewayError as exc:
                raise _runtime.HTTPException(409, _runtime._gateway_error(record, exc)) from None
    
        async def start_emergency_stop(self, record_id):
            record = self.run_record
            if record and record['id'] == record_id and (record['state'] == 'FAILED'):
                failure = record.get('failureReport') or {}
                if (failure.get('gatewayError') or {}).get('code') == 'lease_expired':
                    raise _runtime.HTTPException(409, failure['gatewayError']['reason'])
            if not record or record['id'] != record_id or record['state'] != 'READY':
                raise _runtime.HTTPException(409, '需要已初始化并确认的当前工况')
            algorithm = record['executionBinding']['algorithm']['snapshot']
            if not _runtime.emergency_stop.selected(algorithm) or not record.get('emergencyStopPreparation') or getattr(self, '_trial_admission', None) is not None:
                raise _runtime.HTTPException(409, '未确认制动试验起点或已有启动请求')
            self._check_gateway_loop_start(record)
            self._trial_admission = _runtime.asyncio.current_task()
            try:
                await self.gateway_action('start', record_id=record_id)
                self._check_gateway_loop_start(record)
                if self._gateway_archive is None or self._gateway_archive.truncated:
                    raise _runtime.HTTPException(409, '制动工况缺少完整的归档通道')
                limit = _runtime.emergency_stop.PARAMS['maxSteps']
                self._gateway_action_busy = True
                try:
                    await self._gateway_adapter().admit_algorithm_loop(record, limit)
                finally:
                    self._gateway_action_busy = False
                return self._start_gateway_loop(record, limit, 'brakeLoop', '内置制动诊断控制器')
            except Exception as exc:
                if self.run_record is record and (not record.get('gatewayOutcomeUnknown')) and (record['state'] == 'RUNNING') and (not self._active_gateway_loop()):
                    await self.gateway_action('stop', record_id=record_id)
                if isinstance(exc, _runtime.EngineGatewayError):
                    raise _runtime.HTTPException(409, str(exc)) from exc
                raise
            finally:
                self._trial_admission = None
    
        async def start_baseline_loop(self, record_id, max_steps):
            record, algorithm = self._gateway_loop_binding(record_id, max_steps, limit=_runtime.LEGACY_ALGORITHM_LOOP_MAX_STEPS)
            if algorithm.get('type') != 'control' or algorithm.get('protocol') != 'none' or (algorithm.get('params') or {}).get('runtime') != 'carla-pid-baseline/v1':
                raise _runtime.HTTPException(409, 'the bound algorithm must explicitly declare the CARLA PID functional baseline, not a tested AI')
            configured_limit = (algorithm.get('params') or {}).get('maxSteps')
            if type(configured_limit) is not int or not 1 <= configured_limit <= 60 or max_steps > configured_limit:
                raise _runtime.HTTPException(400, 'maxSteps must not exceed the immutable baseline algorithm limit')
            plugin = algorithm['params'].get('brakePlugin')
            source = 'CARLA official PID / map ground truth / version-bound ' + plugin['transport'].upper() + ' brake plugin' if plugin else 'CARLA official PID / map-ground-truth functional baseline; not tested AI'
            return self._start_gateway_loop(record, max_steps, 'baselineLoop', source)
    
        async def start_algorithm_loop(self, record_id, max_steps, archive_mode='strict'):
            if archive_mode not in ('strict', _runtime.WAL_MODE):
                raise _runtime.HTTPException(400, 'archiveMode must be strict or realtime-wal')
            record, algorithm = self._gateway_loop_binding(record_id, max_steps, limit=_runtime.ALGORITHM_LOOP_MAX_STEPS)
            if not _runtime.is_sensor_rest(algorithm):
                raise _runtime.HTTPException(409, 'continuous algorithm runs require the bound carla-sensor-rest/v1 runtime')
            decision = (record.get('lastSensorAlgorithmDecision') or {}).get('state')
            existing = (record.get('algorithmLoop') or {}).get('state')
            if decision in {'safe-stop', 'invalid-evidence'} or existing in {'failed', 'unknown', 'reconciled-stop-required', 'cancelled'}:
                raise _runtime.HTTPException(409, 'sensor REST Run requires stop after safety, evidence or loop failure')
            if record.get('collisionStopRequired'):
                raise _runtime.HTTPException(409, 'native_collision_stop_required')
            if self._gateway_archive is None or self._gateway_archive.truncated:
                raise _runtime.HTTPException(409, 'continuous algorithm runs require an available native replay journal')
            if (record.get('algorithmLoop') or {}).get('checkpointFailures'):
                raise _runtime.HTTPException(409, 'failed archive requires a confirmed stop')
            self._check_gateway_loop_start(record)
            self._gateway_action_busy = True
            try:
                record['algorithmLoopMaxSteps'] = await self._gateway_adapter().admit_algorithm_loop(record, max_steps)
                archive = self._gateway_archive
                if archive_mode == _runtime.WAL_MODE and archive.mode is None:
                    setup = _runtime.asyncio.create_task(_runtime.asyncio.to_thread(archive.bind_mode, archive_mode))
                    try:
                        await _runtime.asyncio.shield(setup)
                    except _runtime.asyncio.CancelledError:
                        await setup
                        raise
                else:
                    archive.bind_mode(archive_mode)
            except _runtime.EngineGatewayError as exc:
                raise _runtime.HTTPException(409, str(exc)) from None
            except (OSError, ValueError, RuntimeError) as exc:
                _runtime.logger.warning('CARLA recording mode admission failed for %s', record_id, exc_info=True)
                raise _runtime.HTTPException(409, 'recording mode locked or unavailable for this Run') from exc
            finally:
                self._gateway_action_busy = False
            return self._start_gateway_loop(record, max_steps, 'algorithmLoop', 'CARLA native sensor REST / version-bound control', archive_mode=archive_mode)
    
        def _gateway_loop_binding(self, record_id, max_steps, *, limit):
            record = self.run_record
            if not record or record['id'] != record_id or record.get('executionTarget') != 'carla-gateway' or (record['state'] != 'RUNNING'):
                raise _runtime.HTTPException(409, 'an initialized and confirmed RUNNING CARLA gateway Run is required')
            if type(max_steps) is not int or not 1 <= max_steps <= limit:
                raise _runtime.HTTPException(400, f'maxSteps must be an integer from 1 to {limit}')
            algorithm = ((record.get('executionBinding') or {}).get('algorithm') or {}).get('snapshot') or {}
            return (record, algorithm)
    
        def _check_gateway_loop_start(self, record):
            if record.get('taskLinkError') or record.get('snapshotArchiveError'):
                raise _runtime.HTTPException(409, 'Run evidence binding failed; stop required')
            if self._active_gateway_loop() is not None:
                raise _runtime.HTTPException(409, 'one gateway loop is already active; nothing was queued')
            if _runtime.local_versions.switching():
                raise _runtime.HTTPException(409, 'CARLA version switch in progress')
            if record.get('gatewayOutcomeUnknown') or self._gateway_action_busy:
                raise _runtime.HTTPException(409, 'a gateway result is unknown or an action is in flight')
            if not _runtime.gateway_execution_enabled():
                self._guard_gateway_execution(record, 'run a gateway loop')
    
        def _start_gateway_loop(self, record, max_steps, loop_name, source, *, archive_mode='strict'):
            self._check_gateway_loop_start(record)
            admitted_ns = _runtime.perf_counter_ns() if loop_name == 'algorithmLoop' else None
            loop = {'state': 'running', 'completedSteps': 0, 'maxSteps': max_steps, 'startedAt': _runtime._now(), 'finishedAt': None, 'totalWallMs': 0.0, 'stepWallMs': [], 'lastError': None, 'source': source}
            if loop_name == 'algorithmLoop':
                loop.update(stepP95Ms=None, simulationDurationSec=0.0, stageTimingsMs=[], checkpointFailures=0)
                loop['archiveMode'] = archive_mode
                if loop['archiveMode'] == _runtime.WAL_MODE:
                    loop.update(walStepWallMs=[], wal={**self._gateway_archive.wal.stats(), 'published': False})
            elif loop_name == 'brakeLoop':
                loop.update(timingSchemaVersion='1.0', stageTimingsMs=[], stopTimingsMs=None)
            record[loop_name] = loop
            self._gateway_loop_requested_action = None
            self._gateway_loop_task = _runtime.asyncio.create_task(self._run_gateway_loop(record, loop_name, admitted_ns), name=f'carla-{loop_name}')
            return record
    
        async def _run_gateway_loop(self, record, loop_name, admitted_ns):
            loop = record[loop_name]
            external = loop_name == 'algorithmLoop'
            initial_time = record['gatewayExecution']['clock']['simulationTime']
            timed = external or loop_name == 'brakeLoop'
            profile = _runtime.checkpoint_timing.begin_batch() if timed else None
            began_ns = admitted_ns if admitted_ns is not None else _runtime.perf_counter_ns()
            anchor_ns = began_ns
            action = 'advance'
            before_frame = None
            try:
                with _runtime.continuous_advance_batch(record['gatewayExecution']['lease']['binding']) if timed else _runtime.nullcontext():
                    for _ in range(loop['maxSteps']):
                        if self.run_record is not record:
                            raise _runtime.HTTPException(409, 'Run ownership changed while the gateway loop was active')
                        if self._gateway_loop_requested_action:
                            break
                        if not external:
                            anchor_ns = _runtime.perf_counter_ns()
                        before_frame = record['gatewayExecution']['clock']['frame']
                        await self.gateway_action('advance', {}, record_id=record['id'], continuous=external)
                        anchor_ns = self._record_gateway_loop_step(loop, record, anchor_ns, initial_time, external=external)
                        if loop_name == 'brakeLoop':
                            point = record.get('brakeProgress') or {}
                            if point.get('phase') == 'safe-stop' or not point or record.get('collisionStopRequired'):
                                loop['lastError'] = point.get('reason') or '制动工况保护停止'
                            elif point.get('phase') == 'stopped':
                                break
                            elif loop['completedSteps'] >= loop['maxSteps']:
                                loop['lastError'] = '达到步数上限，未确认停车'
                        if external:
                            policy = record.get('lastSensorAlgorithmDecision') or {}
                        else:
                            policy = (record.get('lastBrakeDecision') or {}).get('policy') or {}
                        if policy.get('state') in {'safe-stop', 'invalid-evidence'}:
                            reason = policy.get('reason') or policy['state']
                            loop['lastError'] = f"{reason}; {loop['lastError']}" if loop['lastError'] else reason
                        if record.get('collisionStopRequired'):
                            reason = 'native_collision_stop_required'
                            loop['lastError'] = f"{reason}; {loop['lastError']}" if loop['lastError'] else reason
                        if loop['lastError']:
                            self._gateway_loop_requested_action = 'stop'
                            break
                reached_limit = external and loop['completedSteps'] == loop['maxSteps']
                action = 'stop' if reached_limit else self._gateway_loop_requested_action or 'stop'
                await self.gateway_action(action, record_id=record['id'])
                if action == 'pause' and self._gateway_loop_requested_action == 'stop':
                    action = 'stop'
                    await self.gateway_action(action, record_id=record['id'])
                loop['state'] = 'paused' if action == 'pause' else 'stopped'
            except _runtime.asyncio.CancelledError:
                loop['state'] = 'cancelled'
                loop['lastError'] = 'gateway runner cancelled; no command is automatically retried'
                raise
            except Exception as exc:
                reason = str(getattr(exc, 'detail', exc))
                loop['lastError'] = f"{loop['lastError']}; {reason}" if loop['lastError'] else reason
                loop['state'] = 'failed'
                if not record.get('gatewayOutcomeUnknown') and self.run_record is record and (record['state'] in {'RUNNING', 'PAUSED', 'READY'}) and (action == 'advance' or (action == 'pause' and self._gateway_loop_requested_action == 'stop')):
                    try:
                        action = 'stop'
                        await self.gateway_action('stop', record_id=record['id'])
                    except Exception as stop_error:
                        loop['lastError'] += '; stop result: ' + str(getattr(stop_error, 'detail', stop_error))
                if record.get('gatewayOutcomeUnknown'):
                    loop['state'] = 'unknown'
                    try:
                        await self.reconcile_gateway(record['id'])
                    except (_runtime.HTTPException, _runtime.EngineGatewayError) as reconciliation_error:
                        loop['lastError'] += f'；对账未完成，请人工核对原网关。{reconciliation_error}'
                    if not record.get('gatewayOutcomeUnknown'):
                        loop['state'] = {'STOPPED': 'stopped', 'PAUSED': 'paused'}.get(record['state'], 'reconciled-stop-required')
                        if external and action == 'advance' and (before_frame is not None) and (record['gatewayExecution']['clock']['frame'] == before_frame + 1):
                            self._record_gateway_loop_step(loop, record, anchor_ns, initial_time, external=True)
            finally:
                archive = self._gateway_archive
                if external and archive is not None and (archive.wal is not None) and (loop['state'] != 'paused'):
                    try:
                        await _runtime.asyncio.to_thread(archive.wal.drain)
                    except (OSError, ValueError):
                        self._wal_failure(record, 'CARLA WAL flush failed after interrupted batch')
                    self._wal_progress(record, archive)
                loop['totalWallMs'] = _runtime._loop_wall_ms(_runtime.perf_counter_ns() - began_ns, budget_steps=loop['completedSteps'] if timed else None)
                loop['finishedAt'] = _runtime._now()
                self._gateway_loop_requested_action = None
                _runtime.checkpoint_timing.finish_batch(profile, record.get('runId'))
    
        @staticmethod
        def _record_gateway_loop_step(loop, record, anchor_ns, initial_time, *, external):
            confirmed_ns = _runtime.perf_counter_ns()
            loop['completedSteps'] += 1
            intervals = loop['walStepWallMs'] if loop.get('archiveMode') == _runtime.WAL_MODE else loop['stepWallMs']
            timed = external or 'timingSchemaVersion' in loop
            intervals.append(_runtime._loop_wall_ms(confirmed_ns - anchor_ns, budget_steps=1 if timed else None))
            if external:
                elapsed = sorted(intervals)
                loop['stepP95Ms'] = elapsed[_runtime.math.ceil(len(elapsed) * 0.95) - 1]
                loop['simulationDurationSec'] = round(record['gatewayExecution']['clock']['simulationTime'] - initial_time, 9)
            return confirmed_ns
    
        async def _request_gateway_loop_action(self, action):
            task = self._active_gateway_loop()
            if task is None or task is _runtime.asyncio.current_task():
                return False
            record = self.run_record
            if action == 'stop' or self._gateway_loop_requested_action != 'stop':
                self._gateway_loop_requested_action = action
            await _runtime.asyncio.shield(task)
            states = {'STOPPED', 'PAUSED'} if action == 'pause' else {'STOPPED', 'COMPLETED'}
            if self.run_record is not record or record['state'] not in states or record.get('gatewayOutcomeUnknown'):
                raise _runtime.HTTPException(409, f'gateway loop could not confirm {action}; check the Run status')
            return True
    
        def _apply_gateway_precheck(self, record, report):
            self._transition(record, 'VALIDATING', 'CARLA gateway read-only preflight started')
            record['precheck'] = {'passed': False, 'checks': _runtime.copy.deepcopy(report['checks']), 'checkedAt': report['checkedAt']}
            record['executionReady'] = False
            self._transition(record, 'CREATED', 'precheck failed: ' + '; '.join((row['name'] for row in report['checks'] if not row['passed'])))
            return record
    
        def _transition(self, record: dict, to: str, reason: str) -> dict:
            """Move a Run record to `to`, enforcing the transition table.
    
            Raises HTTPException(409) on an illegal transition. Every
            transition is appended to record["history"] for P14/P15.
            """
            cur = record['state']
            if to not in _runtime.RUN_TRANSITIONS.get(cur, ()):
                raise _runtime._run_illegal(record, f'transition to {to}', ', '.join(_runtime.RUN_TRANSITIONS.get(cur, ())) or 'no further transition')
            record['state'] = to
            record['stateReason'] = reason
            record['updatedAt'] = _runtime._now()
            record['history'].append({'state': to, 'reason': reason, 'at': _runtime._now()})
            return record
    
        def _new_run_record(self, binding: dict, run_cfg: dict) -> dict:
            now = _runtime._now()
            return {'id': str(_runtime.uuid.uuid4()), 'runId': None, 'ownerId': _runtime.run_access.principal.get(), 'creationRequestId': _runtime.run_access.request_id.get(), 'state': 'CREATED', 'stateReason': 'run created', 'scenarioId': binding['scenarioId'], 'scenarioName': binding['scenarioName'], 'versionId': binding['versionId'], 'version': binding['version'], 'snapshotId': binding['snapshotId'], 'snapshotHash': binding['snapshotHash'], 'engine': 'carla-gateway', 'executionTarget': run_cfg.get('executionTarget'), 'targetOrigin': 'explicit' if run_cfg.get('executionTarget') is not None else 'legacy', 'algorithmVersionId': run_cfg.get('algorithmVersionId'), 'npcCount': run_cfg['npcCount'], 'seed': run_cfg['seed'], 'timeScale': run_cfg['timeScale'], 'durationSec': run_cfg.get('durationSec'), 'dynamicsModel': run_cfg['dynamicsModel'], 'participants': run_cfg['participants'], 'boundEnvironment': run_cfg.get('environment'), 'boundParticipants': run_cfg['participants'], 'boundDynamicsModel': run_cfg['dynamicsModel'], 'boundDynamicsParams': run_cfg.get('dynamicsParams'), 'sensorNote': run_cfg.get('sensorNote'), 'environmentNote': run_cfg.get('environmentNote'), 'precheck': None, 'lastSnapshot': None, 'history': [{'state': 'CREATED', 'reason': 'run created', 'at': now}], 'createdAt': now, 'updatedAt': now}
    
        def _resolve_binding(self, scenario_id: Optional[str], version_id: Optional[str]) -> dict:
            """Resolve scenarioId + versionId to an immutable snapshot copy.
    
            versionId None -> latest published version; a scenario without
            versions -> its working draft (noted in the binding). No
            scenarioId -> the default scene, unbound. Returns a binding dict
            with a deep-copied snapshot and its content hash.
            """
            if not scenario_id:
                return {'scenarioId': None, 'scenarioName': None, 'versionId': None, 'version': None, 'snapshotId': None, 'snapshotHash': None, 'snapshot': None, 'draftBinding': False}
            sc = _runtime.scenarios.get(scenario_id)
            if not sc:
                raise _runtime.HTTPException(404, f'scenario {scenario_id} not found')
            versions = _runtime.scenario_versions.get(scenario_id, [])
            version = None
            if version_id:
                version = next((v for v in versions if v['id'] == version_id), None)
                if not version:
                    raise _runtime.HTTPException(404, f'version {version_id} not found in scenario {scenario_id}')
            elif versions:
                version = versions[-1]
            snapshot = _runtime.copy.deepcopy(version['snapshot']) if version else _runtime.copy.deepcopy(sc.get('snapshot'))
            return {'scenarioId': sc['id'], 'scenarioName': sc.get('name'), 'versionId': version['id'] if version else None, 'version': version['version'] if version else None, 'snapshotId': snapshot.get('sceneId') if snapshot else None, 'snapshotHash': _runtime._snapshot_hash(snapshot) if snapshot else None, 'snapshot': snapshot, 'draftBinding': version is None}
    
        async def create_run(self, cfg: dict) -> dict:
            if _runtime.local_versions.switching():
                raise _runtime.HTTPException(409, 'CARLA version switch in progress')
            if self._creating_run or self._gateway_action_busy:
                raise _runtime.HTTPException(409, 'a Run creation is already in flight; no request was queued')
            self._creating_run = True
            try:
                return await self._create_run(cfg)
            finally:
                self._creating_run = False
    
        async def _create_run(self, cfg: dict) -> dict:
            """POST /engine/run: create a Run bound to an immutable snapshot.
    
            Runs the CREATED -> VALIDATING -> INITIALIZING -> READY chain and
            returns the record. A record already in RUNNING/PAUSED (or in an
            in-flight non-terminal state) rejects a second creation with 409.
            A CREATED record (precheck failed, nothing executed yet) is
            discarded and replaced — otherwise it would block every later
            Run with no way out.
            """
            cfg = _runtime._task_run_config(cfg)
            try:
                target = _runtime.execution_target(cfg.get('executionTarget'))
            except ValueError as exc:
                raise _runtime.HTTPException(400, str(exc)) from None
            if target != 'carla-gateway':
                raise _runtime.HTTPException(400, 'executionTarget must be carla-gateway')
            if self.run_record and self.run_record.get('executionTarget') == 'carla-gateway' and (self.run_record.get('gatewayOutcomeUnknown') or self.run_record.get('gatewayExecution', {}).get('lease') is not None):
                raise _runtime.HTTPException(409, 'the existing gateway lease/outcome must be reconciled and released before another Run')
            if self.run_record and self.run_record['state'] not in (*_runtime.RUN_TERMINAL, 'CREATED'):
                raise _runtime._run_illegal(self.run_record, 'create a new run', 'stop the current run first (STOPPED/COMPLETED/FAILED)')
            report = await self.execution_preflight(cfg)
            if any((row['name'] == 'authoring_execution' and (not row['passed']) for row in report['checks'])):
                raise _runtime.HTTPException(409, '制作场景须先完成受控导入和引擎回读')
            snapshot = report['binding'].pop('simulationSnapshot', None)
            expected = cfg.get('expectedSimulationSnapshotHash')
            if 'mode' in cfg and expected is None:
                raise _runtime.HTTPException(409, 'expectedSimulationSnapshotHash is required for this task; run preflight first')
            if expected is not None and expected != (snapshot or {}).get('sha256'):
                raise _runtime.HTTPException(409, 'simulation snapshot changed since preflight')
            gate = next((row for row in report['checks'] if row['name'] == 'simulation_snapshot'))
            if not snapshot or ((cfg.get('mode') or _runtime.simulation_snapshot.dynamics_required(snapshot)) and (not gate['passed'])):
                raise _runtime.HTTPException(409, f"simulation_snapshot: {gate['detail']}")
            binding = report['binding']['scene'] or {'scenarioId': cfg.get('scenarioId'), 'scenarioName': None, 'versionId': cfg.get('versionId'), 'version': None, 'snapshotId': None, 'snapshotHash': None, 'snapshot': None}
            algorithm = report['binding'].get('algorithm') or {}
            run_cfg = {**snapshot['components']['execution']['value']['requested'], 'dynamicsModel': 'carla', 'participants': None, 'executionTarget': target, 'algorithmVersionId': algorithm.get('reference', cfg.get('algorithmVersionId'))}
            record = self._new_run_record(binding, run_cfg)
            report['binding']['simulationSnapshotHash'] = snapshot['sha256']
            record.update(executionBinding=_runtime.copy.deepcopy(report['binding']), executionReady=False, simulationSnapshot=snapshot, taskId=cfg.get('taskId'))
            self.run_record = record
            self.run_id = None
            self.status = 'idle'
            return self._apply_gateway_precheck(record, report)
    
        async def start_run(self, cfg: dict) -> dict:
            record = self.run_record
            if not record:
                raise _runtime.HTTPException(409, 'Create and initialize a CARLA gateway Run before starting.')
            for key in ('executionTarget', 'algorithmVersionId', 'scenarioId', 'versionId'):
                if cfg.get(key) is not None and cfg[key] != record.get(key):
                    raise _runtime.HTTPException(409, f'{key} differs from the current Run binding')
            if cfg.get('dynamicsBinding') is not None or cfg.get('resourceVersions'):
                snapshot = record.get('simulationSnapshot') or {}
                try:
                    declared = _runtime.binding_from_config(cfg, required=False)
                    bound = _runtime.simulation_snapshot.dynamics_binding(snapshot) if snapshot else None
                except ValueError as exc:
                    raise _runtime.HTTPException(409, f'动力学绑定无效：{exc}') from None
                if declared != bound:
                    raise _runtime.HTTPException(409, '动力学绑定与已创建 Run 的冻结绑定不一致，禁止临时替换档案')
            return await self.gateway_action('start')
    
        async def stop_run(self) -> dict:
            if await self._request_gateway_loop_action('stop'):
                return self.run_record
            return await self.gateway_action('stop')
    
        async def pause_run(self) -> dict:
            if (self.run_record or {}).get('brakeLoop'):
                raise _runtime.HTTPException(409, '连续制动测试仅支持提前停止')
            if await self._request_gateway_loop_action('pause'):
                return self.run_record
            return await self.gateway_action('pause')
    
        async def resume_run(self) -> dict:
            return await self.gateway_action('resume')
    
        async def step_once(self) -> dict:
            return await self.gateway_action('step')
    
        async def restart_run(self) -> dict:
            raise _runtime.HTTPException(409, 'Release the terminal Run and create a new CARLA gateway Run.')
    
        async def retry_run(self, run_id: str) -> dict:
            record = self.run_record
            if not record or record['id'] != run_id:
                raise _runtime.HTTPException(404, f'run {run_id} not found')
            if record['state'] != 'FAILED':
                raise _runtime._run_illegal(record, 'retry a run', 'FAILED')
            prior = record.get('gatewayExecution') or {}
            if self._creating_run or self._gateway_action_busy or self._active_gateway_loop() or _runtime.local_versions.switching() or record.get('gatewayOutcomeUnknown') or prior.get('pending') or prior.get('lease'):
                raise _runtime.HTTPException(409, '必须先完成原运行对账与释放，禁止并发重试')
            self._creating_run = True
            try:
                report = await self.execution_preflight({'executionTarget': 'carla-gateway'}, bound=record['executionBinding'])
                fresh = self._new_run_record(record, record)
                for key in ('executionBinding', 'simulationSnapshot', 'taskId', 'boundEnvironment', 'boundParticipants', 'boundDynamicsParams', 'participants'):
                    fresh[key] = _runtime.copy.deepcopy(record.get(key))
                self.run_record = self._apply_gateway_precheck(fresh, report)
                self.run_id, self.status = (None, 'idle')
                return self.run_record
            finally:
                self._creating_run = False
    return EngineManager


