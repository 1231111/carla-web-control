"""A single bounded camera request may be in flight, independent of braking."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import logging
import threading
import time

from fastapi import APIRouter, HTTPException, Request, Response

from cluster_runtime.camera_wire import INFER_PATH, MAX_REQUEST_BYTES, MEDIA_TYPE, READY_PATH

_LOGGER = logging.getLogger(__name__)


async def _body(request):
    if (request.headers.getlist("content-type") != [MEDIA_TYPE]
            or "content-encoding" in request.headers or "transfer-encoding" in request.headers):
        raise HTTPException(415, "Expected an uncompressed camera frame")
    lengths = request.headers.getlist("content-length")
    if len(lengths) != 1 or len(lengths[0]) > 10 or not lengths[0].isascii() or not lengths[0].isdecimal():
        raise HTTPException(400, "A single request length is required")
    length = int(lengths[0])
    if not 0 < length <= MAX_REQUEST_BYTES:
        raise HTTPException(413, "Invalid camera request size")
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > length:
            raise HTTPException(413, "Unexpected camera payload")
        data.extend(part)
    if len(data) != length:
        raise HTTPException(400, "Truncated camera payload")
    return data


def add_camera_routes(app, camera):
    slot = threading.Lock()

    @asynccontextmanager
    async def lifespan(_):
        try:
            yield
        finally:
            await asyncio.to_thread(camera.close)

    router = APIRouter(lifespan=lifespan)

    def release(future):
        slot.release()
        if not future.cancelled():
            future.exception()  # Observe late failures if the HTTP caller disconnected.

    async def call(function, timeout, request=None):
        if not slot.acquire(blocking=False):
            raise HTTPException(503, "Camera busy")
        future = None
        try:
            deadline = time.monotonic() + timeout
            async with asyncio.timeout(timeout):
                args = () if request is None else (await _body(request),)
                future = asyncio.get_running_loop().run_in_executor(None, function, *args, deadline)
                # Client cancellation cannot free a slot while native work is still running.
                future.add_done_callback(release)
                return await asyncio.shield(future)
        except HTTPException:
            raise
        except TimeoutError as exc:
            raise HTTPException(503, "Camera response deadline elapsed") from exc
        except ValueError as exc:
            if request is not None:
                raise HTTPException(400, "Invalid camera frame or model binding") from exc
            raise HTTPException(503, "Camera model unavailable") from exc
        except Exception as exc:
            _LOGGER.warning("Camera unavailable (%s)", type(exc).__name__)
            raise HTTPException(503, "Camera unavailable") from exc
        finally:
            if future is None:
                slot.release()

    @router.get(READY_PATH)
    async def ready():
        return await call(camera.ready, 20.)

    @router.post(INFER_PATH)
    async def infer(request: Request):
        return Response(await call(camera.infer, 10., request), media_type=MEDIA_TYPE)

    app.include_router(router)
