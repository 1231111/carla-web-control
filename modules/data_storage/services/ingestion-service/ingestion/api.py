"""Authenticated v1 transport. All blocking storage work runs off the event loop."""
import asyncio
from pathlib import Path

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from cluster_runtime.data_http import add_read_routes, bounded_body
from cluster_runtime.raw import MAX_PACKET, decode_packet
from cluster_runtime.raw_contracts import (
    MAX_MANIFEST_BYTES, RAW_SENSOR_KINDS, RawPacket, encode_json, valid_frame,
)
from cluster_runtime.transport import service_app, strict_json
from .application import ArchiveIngest


_RUN = "/internal/v1/runs/{run_id}"
_PACKET = _RUN + "/streams/{kind}/packets/{frame}"


def _grant(request):
    grants = request.headers.getlist("x-run-grant")
    if len(grants) != 1 or not grants[0]:
        raise PermissionError("An archive grant is required")
    return grants[0]


async def _object(request, keys):
    data = strict_json(await bounded_body(request, 65536))
    if type(data) is not dict or set(data) != keys:
        raise ValueError("Unexpected archive fields")
    return data


def _frame(kind, frame):
    if (kind not in RAW_SENSOR_KINDS or len(frame) > 16 or not frame.isascii() or not frame.isdecimal()
            or frame != str(int(frame)) or not valid_frame(int(frame))):
        raise ValueError("Invalid stream key")
    return int(frame)


def create_app(directory, token, read_token, *, disk_reserve_bytes=256 * 1024**2):
    if not Path(directory).is_absolute():
        raise ValueError("AW_HIL_INGEST_DIR must name an absolute private directory")
    app = service_app("ingest", token, read_token=read_token)
    app.state.upload_timeout = 1.5
    storage = ArchiveIngest(directory, disk_reserve_bytes=disk_reserve_bytes)
    add_read_routes(app, storage.reader, verify_missing=True)
    # Reserve a slot before reading a potentially 32 MiB request, not after.
    uploads = asyncio.BoundedSemaphore(len(RAW_SENSOR_KINDS))

    @app.get(_RUN + "/watermarks")
    async def watermarks(run_id: str):
        return {"exists": await run_in_threadpool(storage.exists, run_id)}

    @app.post(_RUN + "/bind-start")
    async def bind_start(run_id: str, request: Request):
        data = await _object(request, {"binding", "startFrame", "sensors", "diskReserveBytes"})
        if type(data["binding"]) is not dict or data["binding"].get("runId") != run_id:
            raise ValueError("Run binding does not match route")
        grant = await run_in_threadpool(storage.begin, data["binding"], data["startFrame"],
                                        data["sensors"], data["diskReserveBytes"])
        return {"runId": run_id, "grant": grant}

    @app.put(_PACKET)
    async def put_packet(run_id: str, kind: str, frame: str, request: Request):
        grant = _grant(request)
        number = _frame(kind, frame)
        if uploads.locked():
            raise OSError("Archive upload capacity reached")
        async with uploads:
            body = await bounded_body(request, MAX_PACKET)
            row, payload = await run_in_threadpool(decode_packet, body, kind, number)
            packet = RawPacket(kind, number, row["timestamp"], encode_json(row["metadata"]), payload)
            return await run_in_threadpool(storage.write_packet, run_id, grant, packet)

    @app.delete(_PACKET)
    async def discard(run_id: str, kind: str, frame: str, request: Request):
        await run_in_threadpool(storage.discard_packet, run_id, _grant(request), kind, _frame(kind, frame))
        return {"discarded": True}

    @app.post(_RUN + "/raw-stage")
    async def stage(run_id: str, request: Request):
        grant = _grant(request)
        body = await bounded_body(request, MAX_MANIFEST_BYTES)
        document = await run_in_threadpool(strict_json, body)
        digest = await run_in_threadpool(storage.stage_manifest, run_id, grant, document)
        return {"manifestSha256": digest}

    @app.post(_RUN + "/raw-seal")
    async def seal(run_id: str, request: Request):
        grant = _grant(request)
        data = await _object(request, {"manifestSha256", "deadlineAt", "stageBudgetSeconds"})
        digest = data["manifestSha256"]
        await run_in_threadpool(storage.publish_manifest, run_id, grant, digest,
                                data["deadlineAt"], data["stageBudgetSeconds"])
        return {"runId": run_id, "manifestSha256": digest, "productionAccepted": False}

    @app.post(_RUN + "/receipt")
    async def confirm(run_id: str, request: Request):
        data = await _object(request, {"manifestSha256"})
        return await run_in_threadpool(storage.confirm_receipt, run_id, _grant(request), data["manifestSha256"])

    @app.get(_RUN + "/receipt")
    def confirmed(run_id: str):
        return storage.receipt(run_id)

    @app.post(_RUN + "/abandon")
    async def abandon(run_id: str, request: Request):
        await run_in_threadpool(storage.abandon, run_id, _grant(request))
        return {"abandoned": True}

    return app
