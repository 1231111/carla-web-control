"""L1 HTTP routes. Disk I/O and evidence verification stay off the event loop."""
from pathlib import Path

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

from cluster_runtime.data_http import add_read_routes, bounded_body
from cluster_runtime.raw import MAX_PACKET
from cluster_runtime.raw_contracts import MAX_MANIFEST_BYTES
from cluster_runtime.transport import service_app
from .application import ColdArchive
from .exam_api import add_exam_routes


def create_app(directory, token, read_token, *, sensor_token=None) -> FastAPI:
    app = service_app("archive", token, read_token=read_token,sensor_token=sensor_token)
    archive = ColdArchive(directory)
    add_read_routes(app, archive.reader)
    add_exam_routes(app, Path(directory) / "exam")

    @app.put("/internal/v1/runs/{run_id}/objects/{kind}/{frame}")
    async def put_object(run_id: str, kind: str, frame: int, request: Request):
        body = await bounded_body(request, MAX_PACKET)
        return await run_in_threadpool(archive.put, run_id, kind, frame, body)

    @app.post("/internal/v1/runs/{run_id}/manifests")
    async def publish(run_id: str, request: Request):
        body = await bounded_body(request, MAX_MANIFEST_BYTES)
        return await run_in_threadpool(archive.seal, run_id, body)

    return app
