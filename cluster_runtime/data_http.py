"""Common HTTP boundary for private ingest, replay and long-term storage."""
import asyncio
from contextlib import contextmanager
import os
from pathlib import Path

from fastapi import HTTPException, Response

from cluster_runtime.raw import (FORMATS, decode_packet, encode_packet, validate_manifest, validate_row)
from cluster_runtime.transport import serve, service_app, strict_json, token_from_env
from .raw_contracts import canonical_uuid, encode_json, valid_frame, RAW_SENSOR_KINDS


@contextmanager
def own_directory(directory, role):
    """An OS lock is released on process exit. Keep the durable tier marker."""
    root = Path(directory)
    if not root.is_absolute() or role not in ("ingest", "archive"):
        raise ValueError("An absolute, service-private directory is required")
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".aw-hil-owner").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        marker = lock.read(32)
        if not marker:
            lock.write(role.encode("ascii"))
            lock.flush()
            os.fsync(lock.fileno())
        elif marker != role.encode("ascii"):
            raise ValueError("Storage directory belongs to a different service")
        yield


async def bounded_body(request, limit):
    for key in ("content-length", "content-type", "host", "x-run-grant"):
        if len(request.headers.getlist(key)) > 1:
            raise HTTPException(400, "Ambiguous request headers")
    if "content-encoding" in request.headers or "transfer-encoding" in request.headers:
        raise HTTPException(415, "Encoded request bodies are not supported")
    length = request.headers.get("content-length", "")
    if not length.isascii() or not length.isdecimal() or len(length) > 10:
        raise HTTPException(411, "Content-Length required")
    expected = int(length)
    if expected > limit:
        raise HTTPException(413, "Request too large")
    body = bytearray()
    # Include all chunks in the same deadline, even when the ASGI receive
    # buffer is already populated and can return without yielding.
    loop = asyncio.get_running_loop()
    deadline = loop.time() + getattr(request.app.state, "upload_timeout", 10.)
    try:
        async with asyncio.timeout_at(deadline):
            async for chunk in request.stream():
                if loop.time() >= deadline:
                    raise TimeoutError
                if len(body) + len(chunk) > expected:
                    raise HTTPException(400, "Request exceeds declared size")
                body.extend(chunk)
    except TimeoutError as exc:
        raise HTTPException(408, "Upload deadline elapsed", headers={"Connection": "close"}) from exc
    if len(body) != expected:
        raise HTTPException(400, "Truncated body")
    return bytes(body)


def add_read_routes(app, reader, *, verify_missing=False):
    @app.get("/internal/v1/runs/{run_id}/raw-manifest")
    def manifest(run_id: str):
        canonical_uuid(run_id)
        try:
            doc = validate_manifest(reader.manifest(run_id), run_id)
            return Response(encode_json(doc), media_type="application/json")
        except (ValueError, KeyError, TypeError) as exc:
            raise OSError("Unverifiable manifest") from exc

    @app.get("/internal/v1/runs/{run_id}/streams/{kind}/packets/{frame}")
    def sample(run_id: str, kind: str, frame: int):
        canonical_uuid(run_id)
        if kind not in RAW_SENSOR_KINDS or not valid_frame(frame):
            raise ValueError("Invalid sample address")
        try:
            try:
                row, data = reader.read_sample(run_id, kind, frame)
            except FileNotFoundError:
                if verify_missing:
                    doc = validate_manifest(reader.manifest(run_id), run_id)
                    if any(item["frame"] == frame for sensor in doc["sensors"] if sensor["kind"] == kind
                           for item in sensor["samples"]):
                        raise OSError("Indexed raw sensor packet is missing") from None
                raise
            validate_row(row, kind, frame)
            return Response(encode_packet(row, data), media_type="application/octet-stream")
        except (ValueError, KeyError, TypeError) as exc:
            raise OSError("Unverifiable sample") from exc
