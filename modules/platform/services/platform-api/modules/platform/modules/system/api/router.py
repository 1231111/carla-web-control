"""Module-owned public HTTP routes."""
from fastapi import APIRouter


def build_router(_runtime):
    router = APIRouter()

    @router.get('/api/v1/users')
    async def list_users():
        return _runtime.ok({'users': list(_runtime.users.values())})
    _runtime.list_users = list_users

    @router.post('/api/v1/users')
    async def create_user(request: _runtime.Request, body: _runtime.UserCreate):
        actor = _runtime._require_perm(request, 'delete')
        if body.role not in _runtime.USER_ROLES:
            return _runtime.err(400, f"role: must be one of {', '.join(_runtime.USER_ROLES)}")
        now = _runtime._now()
        rec = {'id': str(_runtime.uuid.uuid4()), 'name': (body.name or '').strip() or 'Untitled User', 'role': body.role, 'createdAt': now, 'updatedAt': now}
        _runtime.users[rec['id']] = rec
        _runtime._mgmt_persist('users', rec['id'], None)
        _runtime._audit(actor, 'create', 'user', rec['id'], rec['name'])
        return _runtime.ok(rec)
    _runtime.create_user = create_user

    @router.get('/api/v1/users/{user_id}')
    async def get_user(user_id: str):
        rec = _runtime.users.get(user_id)
        if not rec:
            raise _runtime.HTTPException(404, f'user {user_id} not found')
        return _runtime.ok(rec)
    _runtime.get_user = get_user

    @router.put('/api/v1/users/{user_id}')
    async def update_user(request: _runtime.Request, user_id: str, body: _runtime.UserUpdate):
        actor = _runtime._require_perm(request, 'delete')
        rec = _runtime.users.get(user_id)
        if not rec:
            raise _runtime.HTTPException(404, f'user {user_id} not found')
        if user_id == 'admin' and body.role is not None and (body.role != 'admin'):
            return _runtime.err(400, 'the seed admin user cannot be demoted')
        if body.role is not None and body.role not in _runtime.USER_ROLES:
            return _runtime.err(400, f"role: must be one of {', '.join(_runtime.USER_ROLES)}")
        previous = _runtime.copy.deepcopy(rec)
        if body.name is not None:
            rec['name'] = body.name.strip() or rec['name']
        if body.role is not None:
            rec['role'] = body.role
        rec['updatedAt'] = _runtime._now()
        _runtime._mgmt_persist('users', user_id, previous)
        _runtime._audit(actor, 'update', 'user', user_id, rec['name'])
        return _runtime.ok(rec)
    _runtime.update_user = update_user

    @router.delete('/api/v1/users/{user_id}')
    async def delete_user(request: _runtime.Request, user_id: str):
        actor = _runtime._require_perm(request, 'delete')
        if user_id == 'admin':
            return _runtime.err(400, 'the seed admin user cannot be deleted')
        rec = _runtime.users.get(user_id)
        if not rec:
            raise _runtime.HTTPException(404, f'user {user_id} not found')
        del _runtime.users[user_id]
        _runtime.management_store.delete('users', user_id)
        _runtime._audit(actor, 'delete', 'user', user_id, rec['name'])
        return _runtime.ok({'deleted': user_id})
    _runtime.delete_user = delete_user

    @router.get('/api/v1/audit-logs')
    async def list_audit_logs(actor: str | None=_runtime.Query(None), entityType: str | None=_runtime.Query(None), limit: int=_runtime.Query(100, ge=1, le=500)):
        out = sorted(_runtime.audit_log_entries, key=lambda e: e.get('createdAt') or '', reverse=True)
        if actor is not None:
            out = [e for e in out if e.get('actorId') == actor]
        if entityType is not None:
            out = [e for e in out if e.get('entityType') == entityType]
        return _runtime.ok({'auditLogs': out[:limit], 'total': len(out)})
    _runtime.list_audit_logs = list_audit_logs
    return router
