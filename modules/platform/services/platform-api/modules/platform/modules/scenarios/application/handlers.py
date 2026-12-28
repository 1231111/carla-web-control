"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations

def bind__snapshot_hash(_runtime):
    def _snapshot_hash(snapshot: dict | None) -> str | None:
        """P13: content hash of a bound snapshot (canonical JSON, sha256).
    
        Two Runs bound to the same snapshot content share the hash; a
        changed snapshot (new version) hashes differently. None when unbound.
        """
        if snapshot is None:
            return None
        canonical = _runtime.json.dumps(snapshot, sort_keys=True, separators=(',', ':'), default=str)
        return _runtime.hashlib.sha256(canonical.encode('utf-8')).hexdigest()
    return _snapshot_hash


def bind__seed_scenarios(_runtime):
    def _seed_scenarios() -> dict:
    
        def sid(name: str) -> str:
            return str(_runtime.uuid.uuid5(_runtime.uuid.NAMESPACE_URL, f'aw-hil:scenario:{name}'))
        now = _runtime._now()
        seeds = [{'id': sid('urban-001'), 'name': 'City Intersection Cruise', 'category': 'urban', 'tags': ['intersection', 'traffic-light'], 'version': 1, 'engine': 'CARLA', 'map': {'mapId': 'Town03'}, 'environment': {'weather': 'clear', 'roadFriction': 0.8}}, {'id': sid('highway-001'), 'name': 'Highway Cruise', 'category': 'highway', 'tags': ['highway', 'cruise'], 'version': 1, 'engine': 'CARLA', 'map': {'mapId': 'Town05'}, 'environment': {'weather': 'clear', 'roadFriction': 0.8}}, {'id': sid('parking-001'), 'name': 'Parking Lot Maneuver', 'category': 'parking', 'tags': ['parking', 'low-speed'], 'version': 1, 'engine': 'CARLA', 'map': {'mapId': 'Town01'}, 'environment': {'weather': 'clear', 'roadFriction': 0.8}}]
        out = {}
        for s in seeds:
            s['projectId'] = None
            s['code'] = _runtime._derive_scenario_code(s['name'], s['id'])
            s['status'] = 'active'
            s['resourceIds'] = []
            snap = _runtime.default_snapshot(s['id'], s['name'], s['map']['mapId'], weather=s['environment']['weather'], road_friction=s['environment']['roadFriction'], created_by='system', created_at=now)
            s['snapshot'] = snap.model_dump(mode='json')
            s['currentVersionId'] = None
            s['createdAt'] = now
            s['updatedAt'] = now
            out[s['id']] = s
        return out
    return _seed_scenarios


def bind__new_version_record(_runtime):
    def _new_version_record(sc: dict, created_by: str='user') -> dict:
        """Build an immutable ScenarioVersionRecord from a scenario's
        current snapshot. The record's snapshot is a deep copy."""
        import copy
        version_no = int(sc.get('version') or 1)
        if _runtime.is_native(sc['snapshot']):
            return {'id': str(_runtime.uuid.uuid4()), 'scenarioId': sc['id'], 'version': f'v{version_no}', 'mapId': (sc.get('map') or {}).get('mapId', ''), 'snapshot': _runtime.parse_scene_snapshot(copy.deepcopy(sc['snapshot'])), 'validationStatus': 'valid', 'createdAt': _runtime._now(), 'createdBy': created_by}
        rec = _runtime.ScenarioVersionRecord(id=str(_runtime.uuid.uuid4()), scenarioId=sc['id'], version=f'v{version_no}', mapId=(sc.get('map') or {}).get('mapId', ''), snapshot=_runtime.SceneSnapshot.model_validate(copy.deepcopy(sc['snapshot'])), validationStatus='valid', createdAt=_runtime._now(), createdBy=created_by)
        return rec.model_dump(mode='json')
    return _new_version_record


def bind__seed_versions(_runtime):
    def _seed_versions() -> None:
        for sc in _runtime.scenarios.values():
            rec = _runtime._new_version_record(sc, created_by='system')
            _runtime.scenario_versions.setdefault(sc['id'], []).append(rec)
            sc['currentVersionId'] = rec['id']
    return _seed_versions


def bind__persist_scenario(_runtime):
    def _persist_scenario(scenario_id: str) -> None:
        """Write one scenario + its versions to disk (atomic).
    
        Raises OSError on failure; callers roll the in-memory change back
        and report 500 so a failed save never looks saved."""
        sc = _runtime.scenarios.get(scenario_id)
        if sc is None:
            return
        _runtime.scenario_storage.save(scenario_id, sc, _runtime.scenario_versions.get(scenario_id, []))
    return _persist_scenario


def bind__load_persisted_scenarios(_runtime):
    def _load_persisted_scenarios() -> None:
        """Merge persisted scenarios over the in-memory seeds at startup.
    
        Persisted files win by id (they are newer edits); corrupt files
        are skipped with a warning and the seed for that id stays. On a
        first boot with an empty data dir, the seeds are persisted so the
        dir is populated."""
        try:
            stored = _runtime.scenario_storage.load_all()
        except Exception as exc:
            _runtime.logger.warning('P12 storage: load_all failed, keeping seeds: %s', exc)
            return
        for sc_id, payload in stored.items():
            sc = payload.get('scenario')
            if not isinstance(sc, dict) or not isinstance(sc.get('snapshot'), dict):
                _runtime.logger.warning('P12 storage: skipping %s (no valid snapshot)', sc_id)
                continue
            _runtime.scenarios[sc_id] = sc
            if isinstance(payload.get('versions'), list):
                _runtime.scenario_versions[sc_id] = payload['versions']
            if _runtime._migrate_scenario_fields(sc):
                try:
                    _runtime._persist_scenario(sc_id)
                except OSError as exc:
                    _runtime.logger.warning('P16 migration: could not re-persist %s: %s', sc_id, exc)
        if not stored:
            for sc_id in list(_runtime.scenarios):
                try:
                    _runtime._persist_scenario(sc_id)
                except OSError as exc:
                    _runtime.logger.warning('P12 storage: could not persist seed %s: %s', sc_id, exc)
    return _load_persisted_scenarios


def bind__validate_scene_assets(_runtime):
    def _validate_scene_assets(snapshot: dict | None, *, verify_files=True, native_source=None) -> None:
        """Authored scenes reference exact registered versions; no silent substitute."""
        try:
            _runtime._actor_asset_registry.validate_scene(snapshot, require_frame=verify_files, verify_files=verify_files,
                                                          native_source=native_source)
            if verify_files:
                doc = (((snapshot or {}).get('metadata') or {}).get('authoringDocument') or {}).get('document')
                road = (doc or {}).get('road') if type(doc) is dict else None
                if type(road) is dict and road.get('source') == 'opendrive':
                    from modules.platform.modules.scenarios.domain.standard_scene_files import StandardSceneFiles
                    try:
                        raw = StandardSceneFiles(_runtime.scenario_storage.data_dir / 'source-files').open_drive_for_load(road.get('sourceFileId'))
                    except FileNotFoundError as exc:
                        raise _runtime.HTTPException(422, '制作场景绑定道路原件不存在') from exc
                    except OSError as exc:
                        raise _runtime.HTTPException(503, '制作场景绑定道路原件暂不可读取，未保存场景') from exc
                    _runtime.verify_road_material(raw, road)
                    from modules.platform.modules.scenarios.domain.authoring_document_v1 import validate_script_lane_refs
                    validate_script_lane_refs(doc, raw)
        except _runtime.AssetError as exc:
            raise _runtime.HTTPException(exc.status, str(exc)) from exc
        except ValueError as exc:
            raise _runtime.HTTPException(422, str(exc)) from exc
    return _validate_scene_assets


