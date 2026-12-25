"""Explicit test-only host context; no engine, production data or main import."""
import copy
from types import SimpleNamespace
import uuid

from fastapi import HTTPException, Query, Request
from fastapi.responses import JSONResponse

from modules.platform.modules.projects.application.handlers import bind__project_counts
from modules.platform.modules.projects.contracts.requests import ProjectCreate, ProjectUpdate
from modules.platform.modules.system.application.handlers import (
    bind__actor_from_request, bind__mgmt_persist, bind__require_perm,
)
from modules.platform.modules.system.infrastructure.management_store import JsonFileManagementStore


def create_context(directory):
    context = SimpleNamespace(
        copy=copy, uuid=uuid, Query=Query, Request=Request, HTTPException=HTTPException,
        ProjectCreate=ProjectCreate, ProjectUpdate=ProjectUpdate,
        projects={}, scenarios={}, test_plans={}, test_tasks={}, requirements={}, defects={},
        acceptances={}, audit=[], management_store=JsonFileManagementStore(directory),
        users={role: {"id": role, "name": role, "role": role}
               for role in ("admin", "operator", "viewer")},
        principal_from_request=lambda request, users: None,
        _now=lambda: "2026-12-24T00:00:00Z",  # Synthetic test clock only.
        _slug_code=lambda name, fallback: fallback,
        ok=lambda data: {"code": 0, "message": "success", "data": data},
        err=lambda code, message, status=400: JSONResponse(
            status_code=status, content={"code": code, "message": message, "data": {}}),
    )
    context._MGMT = {"projects": context.projects, "requirements": context.requirements,
                     "defects": context.defects, "acceptances": context.acceptances}
    context._actor_from_request = bind__actor_from_request(context)
    context._require_perm = bind__require_perm(context)
    context._mgmt_persist = bind__mgmt_persist(context)
    context._project_counts = bind__project_counts(context)
    context._audit = lambda *entry: context.audit.append(entry)
    return context
