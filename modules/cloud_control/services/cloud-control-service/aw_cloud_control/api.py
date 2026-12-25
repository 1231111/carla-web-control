"""HTTP boundary. The isolated receiver relies on an unproxied ASGI peer address."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import hmac
import ipaddress
import json
import logging
import re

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


def create_app(settings=None, *, service=None, cluster=False):
    control = service or ControlService(settings or Settings.load())
    cfg = control.settings
    if cluster and (cfg.mode != "production" or cfg.test_key):
        raise ValueError("Cross-host cloud control forbids isolated mode and injector credentials")

    async def watchdog():
        try:
            while control.ready and not control.journal.failed:
                await asyncio.sleep(min(0.25, cfg.ack_timeout_ms / 2000))
                if control.pending:
                    await asyncio.to_thread(control.expire)
        except Exception:
            control.journal.failed = True
            log.exception("cloud timeout watchdog stopped")

    @asynccontextmanager
    async def lifespan(_app):
        with control.running():
            task = asyncio.create_task(watchdog())
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title="AW-HIL Cloud Control", lifespan=lifespan, docs_url=None,
                  redoc_url=None, openapi_url=None, redirect_slashes=False)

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

    return app
