"""Module-owned public HTTP routes."""
from fastapi import APIRouter


def build_router(_runtime):
    router = APIRouter()

    @router.get('/api/v1/projects')
    async def list_projects(status: str | None=_runtime.Query(None)):
        out = list(_runtime.projects.values())
        if status is not None:
            out = [p for p in out if p.get('status') == status]
        return _runtime.ok({'projects': out})
    _runtime.list_projects = list_projects

    @router.post('/api/v1/projects')
    async def create_project(request: _runtime.Request, body: _runtime.ProjectCreate):
        actor = _runtime._require_perm(request, 'write')
        now = _runtime._now()
        name = (body.name or '').strip() or 'Untitled Project'
        code = body.code.strip() if body.code else _runtime._slug_code(name, f'project-{_runtime.uuid.uuid4().hex[:8]}')
        if any((p.get('code') == code for p in _runtime.projects.values())):
            return _runtime.err(400, f"code: code '{code}' already exists")
        proj = {'id': str(_runtime.uuid.uuid4()), 'code': code, 'name': name, 'description': body.description or '', 'status': 'active', 'createdAt': now, 'updatedAt': now}
        _runtime.projects[proj['id']] = proj
        _runtime._mgmt_persist('projects', proj['id'], None)
        _runtime._audit(actor, 'create', 'project', proj['id'], name)
        return _runtime.ok(proj)
    _runtime.create_project = create_project

    @router.get('/api/v1/projects/{project_id}')
    async def get_project(project_id: str):
        proj = _runtime.projects.get(project_id)
        if not proj:
            raise _runtime.HTTPException(404, f'project {project_id} not found')
        return _runtime.ok({**proj, **_runtime._project_counts(project_id)})
    _runtime.get_project = get_project

    @router.put('/api/v1/projects/{project_id}')
    async def update_project(request: _runtime.Request, project_id: str, body: _runtime.ProjectUpdate):
        actor = _runtime._require_perm(request, 'write')
        proj = _runtime.projects.get(project_id)
        if not proj:
            raise _runtime.HTTPException(404, f'project {project_id} not found')
        previous = _runtime.copy.deepcopy(proj)
        if body.name is not None:
            proj['name'] = body.name.strip() or proj['name']
        if body.description is not None:
            proj['description'] = body.description
        proj['updatedAt'] = _runtime._now()
        _runtime._mgmt_persist('projects', project_id, previous)
        _runtime._audit(actor, 'update', 'project', project_id, proj['name'])
        return _runtime.ok(proj)
    _runtime.update_project = update_project

    @router.post('/api/v1/projects/{project_id}/archive')
    async def archive_project(request: _runtime.Request, project_id: str):
        actor = _runtime._require_perm(request, 'delete')
        proj = _runtime.projects.get(project_id)
        if not proj:
            raise _runtime.HTTPException(404, f'project {project_id} not found')
        if proj.get('status') == 'archived':
            return _runtime.err(400, 'project is already archived')
        previous = _runtime.copy.deepcopy(proj)
        proj['status'] = 'archived'
        proj['updatedAt'] = _runtime._now()
        _runtime._mgmt_persist('projects', project_id, previous)
        _runtime._audit(actor, 'archive', 'project', project_id, proj['name'])
        return _runtime.ok(proj)
    _runtime.archive_project = archive_project

    @router.delete('/api/v1/projects/{project_id}')
    async def delete_project(request: _runtime.Request, project_id: str):
        actor = _runtime._require_perm(request, 'delete')
        proj = _runtime.projects.get(project_id)
        if not proj:
            raise _runtime.HTTPException(404, f'project {project_id} not found')
        counts = _runtime._project_counts(project_id)
        if any(counts.values()):
            return _runtime.err(400, f'project has linked items: {counts} — remove them before deleting the project')
        del _runtime.projects[project_id]
        _runtime.management_store.delete('projects', project_id)
        _runtime._audit(actor, 'delete', 'project', project_id, proj['name'])
        return _runtime.ok({'deleted': project_id})
    _runtime.delete_project = delete_project
    return router
