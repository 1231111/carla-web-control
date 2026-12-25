"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations

def bind__now(_runtime):
    def _now() -> str:
        return _runtime.datetime.now(_runtime.timezone.utc).isoformat()
    return _now


def bind__latest_rule(_runtime):
    def _latest_rule() -> dict | None:
        """The newest rule (highest v<N>)."""
        best = None
        best_n = -1
        for rule in _runtime.eval_rules.values():
            version = str(rule.get('version') or '')
            try:
                n = int(version.lstrip('v'))
            except ValueError:
                continue
            if n > best_n:
                best, best_n = (rule, n)
        return best
    return _latest_rule


def bind__is_live_running(_runtime):
    def _is_live_running() -> bool:
        """True while a live Run is RUNNING or PAUSED (blocks cleanup)."""
        rec = _runtime.manager.run_record
        return bool(rec and rec.get('state') in ('RUNNING', 'PAUSED'))
    return _is_live_running


def bind__run_illegal(_runtime):
    def _run_illegal(record: dict | None, action: str, expected: str) -> _runtime.HTTPException:
        """409 with a field-level reason for an illegal Run transition."""
        state = record['state'] if record else 'none'
        return _runtime.HTTPException(409, f'state: cannot {action} in state {state} (expected {expected})')
    return _run_illegal


def bind__validate_duration_sec(_runtime):
    def _validate_duration_sec(value) -> float | None:
        """P14: planned duration (A94) — None = no auto-completion, else
        1–3600 s of sim time. Shared by create and the READY-start override."""
        if value is None:
            return None
        try:
            duration_sec = float(value)
        except (TypeError, ValueError):
            raise _runtime.HTTPException(400, 'durationSec must be a number')
        if not 1 <= duration_sec <= 3600:
            raise _runtime.HTTPException(400, 'durationSec must be 1-3600')
        return duration_sec
    return _validate_duration_sec


def bind__loop_wall_ms(_runtime):
    def _loop_wall_ms(elapsed_ns: int, *, budget_steps: int | None=None) -> float:
        """Keep three decimals without rounding a §73 deadline miss into a pass."""
        rounded = round(elapsed_ns / 1000000, 3)
        if budget_steps:
            limit_ms = budget_steps * 50
            if elapsed_ns > limit_ms * 1000000 and rounded == limit_ms:
                return limit_ms + 0.001
        return rounded
    return _loop_wall_ms


def bind__brake_stage(_runtime):
    @_runtime.contextmanager
    def _brake_stage(result, key):
        """Measured subsets of platform confirmation, never an additional checkpoint."""
        row = result.get('brakeTimingMs')
        if row is None:
            yield
            return
        start = _runtime.perf_counter_ns()
        try:
            yield
        finally:
            row[key] = _runtime._loop_wall_ms(_runtime.perf_counter_ns() - start)
    return _brake_stage


def bind_run_detail(_runtime):
    async def run_detail(run_id: str):
        """P13: Run detail with binding, state history and precheck result."""
        task = _runtime._task_for_run(run_id)
        if _runtime.is_fleet(task):
            return _runtime.ok(_runtime.fleet_runs.view(await _runtime.fleet_runs.refresh(task, run_id)))
        record = _runtime.manager.run_record
        if not record or record['id'] != run_id:
            raise _runtime.HTTPException(404, f'run {run_id} not found')
        archive = _runtime.manager._gateway_archive
        if archive is not None and archive.wal is not None:
            _runtime.manager._wal_progress(record, archive)
        return _runtime.ok(record)
    return run_detail


def bind__public_metric(_runtime):
    def _public_metric(rec: dict) -> dict:
        """Stored metric record -> API shape (public id + version)."""
        out = dict(rec)
        out['id'] = rec.get('metricId') or rec.get('id')
        return out
    return _public_metric


def bind__native_precision_report(_runtime):
    def _native_precision_report(source, *, observation, clock=None, run_id=None, archive_coverage=None):
        clock = clock or {}
        return _runtime.ok({'source': source, 'status': 'incomplete', 'measurementStatus': 'not_measured', 'generatedAt': _runtime._now(), 'runId': run_id, 'frameId': clock.get('frame'), 'simulationTime': clock.get('simulationTime'), 'observation': observation, 'sensors': {'archiveCoverage': archive_coverage, 'errorStats': None, 'thresholdsProposed': None, 'withinProposedThresholds': None}, 'timing': None, 'limitations': ['Calibrated CARLA sensor RMSE requires same-frame measurements and calibrated reference geometry.']})
    return _native_precision_report


def bind__observe_gateway_precision(_runtime):
    async def _observe_gateway_precision():
        try:
            session = (await _runtime.gateway_client.observe())['session']
        except _runtime.EngineGatewayError as exc:
            return _runtime._native_precision_report('carla-gateway', observation={'status': 'unavailable', 'reason': exc.reason})
        clock = session['clock']
        fresh = all((clock[key] is not None for key in ('frame', 'simulationTime', 'ageMs'))) and clock['ageMs'] <= 1500
        status = 'unavailable' if not session['connected'] else 'live' if fresh else 'stale'
        return _runtime._native_precision_report('carla-gateway', clock=clock if status == 'live' else None, observation={'status': status, 'scope': 'live_session', 'gatewayId': session['gatewayId'], 'source': session['source'], 'clock': clock, 'sensors': session['sensors']})
    return _observe_gateway_precision


