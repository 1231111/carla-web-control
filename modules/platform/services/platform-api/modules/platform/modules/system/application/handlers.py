"""Module use cases with an explicitly supplied platform context."""
from __future__ import annotations

def bind__load_management(_runtime):
    def _load_management() -> None:
        """Load all management collections into memory; seed the admin user."""
        try:
            for kind, table in _runtime._MGMT.items():
                for rec in _runtime.management_store.list(kind):
                    if isinstance(rec, dict) and rec.get('id'):
                        if kind == 'resources' and rec.get('type') == 'vehicle':
                            try:
                                _runtime._verify_stored_vehicle(rec)
                            except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
                                _runtime.logger.warning('Skipping resource with invalid vehicle evidence: %s', rec['id'])
                                continue
                        table[rec['id']] = rec
        except Exception as exc:
            _runtime.logger.warning('P16 storage: load failed, starting empty: %s', exc)
        try:
            entries = _runtime.management_store.list('audit-logs')
            entries.sort(key=lambda e: e.get('createdAt') or '')
            _runtime.audit_log_entries.extend(entries[-_runtime.AUDIT_MEMORY_LIMIT:])
        except Exception as exc:
            _runtime.logger.warning('P16 storage: audit load failed: %s', exc)
        if 'admin' not in _runtime.users:
            now = _runtime._now()
            admin = {'id': 'admin', 'name': '管理员', 'role': 'admin', 'createdAt': now, 'updatedAt': now}
            _runtime.users['admin'] = admin
            try:
                _runtime.management_store.save('users', admin)
            except OSError as exc:
                _runtime.logger.warning('P16 storage: could not persist seed admin: %s', exc)
    return _load_management


def bind__mgmt_persist(_runtime):
    def _mgmt_persist(kind: str, record_id: str, previous: dict | None) -> None:
        """Persist one management record; roll memory back and 500 on failure."""
        try:
            _runtime.management_store.save(kind, _runtime._MGMT[kind][record_id])
        except OSError as exc:
            if previous is None:
                _runtime._MGMT[kind].pop(record_id, None)
            else:
                _runtime._MGMT[kind][record_id] = previous
            raise _runtime.HTTPException(500, f'failed to persist {kind}: {exc}')
    return _mgmt_persist


def bind__actor_from_request(_runtime):
    def _actor_from_request(request: _runtime.Request) -> dict:
        """Resolve the acting user from the X-AW-User header.
    
        Single-user default: no header means the seeded admin (the platform
        runs locally for one user). A header naming an unknown user is a 403
        — silently falling back to admin would hide a misconfiguration.
        """
        authenticated = getattr(request.state, 'run_actor', None)
        if authenticated is not None:
            return authenticated
        authenticated = getattr(request.state, 'platform_session_actor', None)
        if authenticated is not None:
            return {key: authenticated[key] for key in ('id', 'name', 'role')}
        session_actor = _runtime.principal_from_request(request, _runtime.users)
        if session_actor is not None:
            return {key: session_actor[key] for key in ('id', 'name', 'role')}
        user_id = request.headers.get('X-AW-User')
        if not user_id:
            return _runtime.users['admin']
        user = _runtime.users.get(user_id)
        if not user:
            raise _runtime.HTTPException(403, f"unknown user '{user_id}'")
        return user
    return _actor_from_request


def bind__require_perm(_runtime):
    def _require_perm(request: _runtime.Request, action: str) -> dict:
        """Enforce backend permission checks for management writes (§8).
    
        action "write": create / update / submit / cancel / retry /
        health-check / publish. action "delete": delete / archive / user
        management. admin: everything; operator: write only; viewer:
        read-only. Returns the actor (for audit).
        """
        actor = _runtime._actor_from_request(request)
        role = actor.get('role')
        if role == 'admin':
            return actor
        if action == 'write' and role == 'operator':
            return actor
        raise _runtime.HTTPException(403, f"permission denied: role '{role}' cannot '{action}'")
    return _require_perm


def bind__audit(_runtime):
    def _audit(actor: dict, action: str, entity_type: str, entity_id: str, detail: str='', *, required=False) -> None:
        """Run admission requires evidence before any new control action."""
        entry = {'id': str(_runtime.uuid.uuid4()), 'actorId': actor.get('id'), 'actorName': actor.get('name'), 'action': action, 'entityType': entity_type, 'entityId': entity_id, 'detail': detail, 'createdAt': _runtime._now()}
        try:
            _runtime.management_store.save('audit-logs', entry)
        except OSError as exc:
            if required:
                raise
            _runtime.logger.warning('P16 audit: could not persist entry: %s', exc)
        _runtime.audit_log_entries.append(entry)
        if len(_runtime.audit_log_entries) > _runtime.AUDIT_MEMORY_LIMIT:
            del _runtime.audit_log_entries[:len(_runtime.audit_log_entries) - _runtime.AUDIT_MEMORY_LIMIT]
    return _audit


