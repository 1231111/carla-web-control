"""Standalone algorithm-center service entry point."""
from __future__ import annotations

from hmac import compare_digest

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .application.catalog import AlgorithmCatalog
from .api.router import build_algorithm_router
from .api.internal import build_internal_router
from .infrastructure.json_store import JsonAlgorithmRepository
from .infrastructure.credentials import service_token


catalog = AlgorithmCatalog(JsonAlgorithmRepository())
app = FastAPI(title="AW-HIL algorithm-center", version="1")


@app.middleware("http")
async def service_auth(request: Request, call_next):
    expected = service_token()
    supplied = request.headers.get("authorization", "")
    if request.url.path != "/health" and (not expected or not compare_digest(supplied.encode(), ("Bearer " + expected).encode())):
        return JSONResponse(status_code=401, content={"code": 401, "message": "algorithm-center authentication required", "data": {}})
    return await call_next(request)


def _require_permission(request, action):
    # A standalone module has a service token boundary. User authorization is
    # injected by platform-shell when it mounts the same route factory.
    if action != "write":
        return {"id": "service", "name": "algorithm-center", "role": "service"}
    return {"id": "service", "name": "algorithm-center", "role": "service"}


def _audit(*_args, **_kwargs):
    return None


app.include_router(build_algorithm_router(catalog, require_permission=_require_permission,
                                          audit=_audit, now=lambda: "", audit_entity="algorithm-center"),
                   prefix="/api/v1/algorithms", tags=["algorithm-center"])
app.include_router(build_internal_router(catalog), tags=["algorithm-center-internal"])


@app.get("/health")
def health():
    return {"service": "algorithm-center", "schemaVersion": "aw-hil.algorithm-center/1",
            "status": "ready", "contractOnly": True}
