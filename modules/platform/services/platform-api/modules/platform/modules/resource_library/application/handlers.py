"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations

def bind__actor_asset_references(_runtime):
    def _actor_asset_references(asset_id: str) -> list[dict]:
        """Scan current and immutable authored scenario documents plus existing refs."""
        refs = []
        for resource in _runtime.resources.values():
            if resource.get('type') == _runtime.ASSET_RESOURCE_TYPE and resource.get('assetId') == asset_id:
                refs.extend(_runtime._resource_references(resource['id']))
        seen = {(row.get('type'), row.get('id'), row.get('version')) for row in refs}
        for scenario_id, scenario in _runtime.scenarios.items():
            snapshots = [scenario.get('snapshot')] + [row.get('snapshot') for row in _runtime.scenario_versions.get(scenario_id, [])]
            for snapshot in snapshots:
                document = (((snapshot or {}).get('metadata') or {}).get('authoringDocument') or {}).get('document')
                actors = (document or {}).get('actors') if isinstance(document, dict) else []
                for actor in actors or []:
                    if isinstance(actor, dict) and actor.get('assetId') == asset_id:
                        key = ('scenario-asset', scenario_id, (snapshot or {}).get('sceneId'))
                        if key not in seen:
                            refs.append({'type': key[0], 'id': scenario_id, 'version': (snapshot or {}).get('sceneId'), 'name': scenario.get('name')})
                            seen.add(key)
        return refs
    return _actor_asset_references


def bind__persist_actor_asset(_runtime):
    def _persist_actor_asset(record: dict, previous: dict | None) -> None:
        """Registry publishes memory only after this writer successfully returns."""
        try:
            _runtime.management_store.save('resources', record, must_not_exist=previous is None)
        except FileExistsError as exc:
            raise _runtime.AssetError(409, '资产编号已在存储层保留，禁止覆盖已有或损坏档案，请管理员核对') from exc
        except _runtime.ManagementPublicationUnknown as exc:
            raise _runtime.AssetError(502, '资产记录已发布但清理未确认，结果未知，请核对存储后恢复', unknown=True) from exc
    return _persist_actor_asset


def bind__actor_asset_auth(_runtime):
    def _actor_asset_auth(request: _runtime.Request, action: str):
        session_actor = _runtime.principal_from_request(request, _runtime.users)
        if session_actor is not None:
            if action == 'read':
                return {key: session_actor[key] for key in ('id', 'name', 'role')}
            return _runtime._require_perm(request, 'delete' if action == 'delete' else 'write')
        identities = request.headers.getlist('X-AW-User')
        user_id = identities[0] if len(identities) == 1 else None
        if not user_id or user_id not in _runtime.users:
            raise _runtime.HTTPException(401, '资产接口需要经可信入口注入的用户身份')
        if action == 'read' and _runtime.users[user_id].get('role') in ('admin', 'operator', 'viewer'):
            return _runtime.users[user_id]
        return _runtime._require_perm(request, 'delete' if action == 'delete' else 'write')
    return _actor_asset_auth


def bind__model_studio_auth(_runtime):
    def _model_studio_auth(request: _runtime.Request, action: str):
        """读：沿用平台身份解析；写：write 权限；签核：admin / operator。"""
        if action == 'read':
            return _runtime._actor_from_request(request)
        actor = _runtime._require_perm(request, 'write')
        if action == 'approve' and actor.get('role') not in ('admin', 'operator'):
            raise _runtime.HTTPException(403, '签核需要管理员或操作员权限')
        return actor
    return _model_studio_auth


def bind__dynamics_report_for_run(_runtime):
    from modules.platform.modules.evaluation.api.dynamics_reports import dynamics_report_query

    query = dynamics_report_query(task_for_run=lambda run: _runtime._task_for_run(run),
        is_fleet=lambda task: _runtime.is_fleet(task),
        fleet_record=lambda task, run: _runtime.fleet_runs.load(task, run),
        replay_record=lambda run: _runtime.replay_store.load(run),
        evaluations=lambda: tuple(_runtime.evaluations.values()),
        build_report=lambda *args: _runtime.build_dynamics_report(*args),
        dynamics_binding=lambda snapshot: _runtime.simulation_snapshot.dynamics_binding(snapshot),
        fleet_unavailable=_runtime.HTTPException)

    def _dynamics_report_for_run(run_id: str) -> dict | None:
        """Compatibility URL delegates Run evidence selection to its public owner."""
        return query(run_id)
    return _dynamics_report_for_run


