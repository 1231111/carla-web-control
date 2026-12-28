"""HTTP boundary. The isolated receiver relies on an unproxied ASGI peer address."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import hmac
import ipaddress
import json
import logging
import re
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from .protocol import CLOUD, POLICY, Settings, check
from .service import ControlService

log = logging.getLogger("uvicorn.error")


def unique_pairs(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs), "duplicate_fields", 400)
    return result


def invalid_constant(_):
    raise ValueError("not JSON")


async def decode_body(request):
    check(request.headers.get("content-type", "").split(";")[0].strip().lower() == "application/json",
          "json_required", 415)
    raw = bytearray()
    async for data in request.stream():
        check(len(raw) + len(data) <= 16384, "body_too_large", 413)
        raw.extend(data)
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(400, "invalid_json") from exc


def direct_peer(request):
    if any(h in {"forwarded", "via", "x-real-ip", "x-client-cert", "x-ssl-client-cert"}
           or h.startswith("x-forwarded-") for h in request.headers):
        return None
    try:
        return request.client and ipaddress.ip_address(request.client.host)
    except ValueError:
        return None


def create_app(settings=None, *, service=None, cluster=False, exam_service=None):
    control = service or ControlService(settings or Settings.load())
    cfg = control.settings
    if cluster and (cfg.mode != "production" or cfg.test_key):
        raise ValueError("Cross-host cloud control forbids isolated mode and injector credentials")
    # Runtime packages carry cluster_runtime locally; source checkouts resolve
    # it explicitly so the documented `python -m aw_cloud_control` still works.
    import importlib.util
    from pathlib import Path
    import sys
    if importlib.util.find_spec("cluster_runtime") is None:
        directory = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location("_aw_cloud_exam_layout", directory / "source_layout.py")
        layout = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(layout)
        sys.path.insert(0, str(layout.shared_root().parent))
    from .exam import ExamCloudControl
    from .exam_api import build_exam_router
    exam = exam_service or ExamCloudControl(cfg)

    async def watchdog():
        try:
            while control.ready and not control.journal.failed:
                await asyncio.sleep(min(0.25, cfg.ack_timeout_ms / 2000))
                if control.pending:
                    await asyncio.to_thread(control.expire)
                await asyncio.to_thread(exam.expire)
        except Exception:
            control.journal.failed = True
            log.exception("cloud timeout watchdog stopped")

    @asynccontextmanager
    async def lifespan(_app):
        with control.running(), exam.running():
            task = asyncio.create_task(watchdog())
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title="AW-HIL Cloud Control", lifespan=lifespan, docs_url=None,
                  redoc_url=None, openapi_url=None, redirect_slashes=False)
    instance_id = str(uuid.uuid4())

    def authorize(request, key):
        if cluster:
            # The cluster entry point requires a client certificate at the TLS
            # listener and disables proxy headers. Never infer HTTPS from headers.
            check(request.scope.get("scheme") == "https" and direct_peer(request), "direct_tls_required", 403)
        credentials = request.headers.getlist("authorization")
        check(len(credentials) == 1 and hmac.compare_digest(credentials[0].encode("latin1"),
                                                           b"Bearer " + key.encode()), "unauthorized", 401)

    @app.get("/health")
    async def health(request: Request):
        if cluster:
            authorize(request, cfg.admin_key)
        check(control.ready and not control.journal.failed, "audit_unavailable", 503)
        return {"status": "ok", "mode": cfg.mode, "cloudVersion": CLOUD,
                "policyVersion": POLICY, "productionAccepted": False}

    @app.get("/internal/v1/capabilities")
    async def capabilities(request: Request):
        from cluster_runtime.transport import VERSION, VERSION_HEADER
        authorize(request, cfg.admin_key)
        check(request.headers.getlist(VERSION_HEADER.lower()) == [VERSION], "cluster_contract_version", 409)
        ready = control.ready and not control.journal.failed and exam.ready and not exam.journal.failed
        return JSONResponse({"service": "cloud-control", "instanceId": instance_id, "contractVersion": VERSION,
            "contractVersions": [VERSION, "cloud_control/1", "aw-hil.cloud-exam-run/1"],
            "features": ["cloud-control", "cloud-exam"], "ready": ready, "productionAccepted": False},
            status_code=200 if ready else 503)

    async def process(request, run_id, operation):
        check(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,127}", run_id), "invalid_run_id")
        injection = operation == "inject"
        if injection:
            peer = direct_peer(request)
            check(not cluster and cfg.mode == "isolated" and peer and peer.is_loopback, "injection_disabled", 403)
        authorize(request, cfg.test_key if injection else cfg.admin_key)
        check(control.ready and not control.journal.failed, "audit_unavailable", 503)
        body = None if operation == "query" else await decode_body(request)
        try:
            reply = await asyncio.to_thread(control.execute, run_id, operation, body)
        except OSError as exc:
            log.exception("cloud persistence failure")
            raise HTTPException(503, "audit_unavailable") from exc
        return JSONResponse(reply, headers={"Cache-Control": "no-store"})

    @app.get("/v1/runs/{run_id}")
    async def query(request: Request, run_id: str):
        return await process(request, run_id, "query")

    @app.post("/v1/runs/{run_id}/{operation}")
    async def dispatch(request: Request, run_id: str, operation: str):
        check(operation in ("inject", "schedule", "ack"), "unknown_operation", 404)
        return await process(request, run_id, operation)

    app.include_router(build_exam_router(exam, authorize, cfg.admin_key))

    return app
