"""Authenticated archive endpoints mounted on the existing mTLS service."""
from fastapi import HTTPException, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from cluster_runtime.data_http import bounded_body
from cluster_runtime.transport import strict_json
from .exam_archive import ExamArchive, MAX_BLOB_BYTES, MAX_DOCUMENT_BYTES


def add_exam_routes(app, directory):
    archive = ExamArchive(directory)

    async def document(request, limit=MAX_DOCUMENT_BYTES):
        raw = await bounded_body(request, limit)
        value = strict_json(raw)
        if not isinstance(value, dict):
            raise HTTPException(422, "evidence document must be an object")
        return value

    async def invoke(callback, *args):
        try:
            return await run_in_threadpool(callback, *args)
        except FileNotFoundError:
            raise HTTPException(404, "evidence not found") from None
        except FileExistsError:
            raise HTTPException(409, "immutable evidence conflict") from None
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/internal/v1/exam/runs/{run_id}/freeze")
    async def freeze(run_id: str, request: Request):
        return await invoke(archive.freeze, run_id, await document(request))

    @app.post("/internal/v1/exam/runs/{run_id}/execution/claim")
    async def claim_execution(run_id: str, request: Request):
        return await invoke(archive.claim_execution, run_id, await document(request, MAX_DOCUMENT_BYTES+4096))

    @app.get("/internal/v1/exam/runs/{run_id}/execution")
    async def execution_status(run_id: str):
        return await invoke(archive.execution_status, run_id)

    @app.post("/internal/v1/exam/runs/{run_id}/execution/finish")
    async def finish_execution(run_id: str, request: Request):
        return await invoke(archive.finish_execution, run_id, await document(request))

    @app.get("/internal/v1/exam/execution-worlds/{world_id}")
    async def world_execution_status(world_id: str):
        return await invoke(archive.world_execution_status, world_id)

    @app.put("/internal/v1/exam/runs/{run_id}/blobs/{vehicle_id}/{frame}/{input_id}")
    async def put_blob(run_id: str, vehicle_id: str, frame: int, input_id: str, request: Request):
        raw = await bounded_body(request, MAX_BLOB_BYTES)
        encoding = request.headers.get("x-aw-encoding", "")
        return await invoke(archive.blob, run_id, vehicle_id, frame, input_id, raw, {"encoding": encoding})

    @app.get("/internal/v1/exam/runs/{run_id}/blobs/{sha}")
    async def get_blob(run_id: str, sha: str):
        raw = await invoke(archive.read_blob, run_id, sha)
        return Response(raw, media_type="application/octet-stream", headers={"X-Content-SHA256": sha})

    @app.post("/internal/v1/exam/runs/{run_id}/frames")
    async def frame(run_id: str, request: Request):
        return await invoke(archive.append_frame, run_id, await document(request))

    @app.post("/internal/v1/exam/runs/{run_id}/seal")
    async def seal(run_id: str, request: Request):
        return await invoke(archive.seal, run_id, await document(request))

    @app.post("/internal/v1/exam/runs/{run_id}/incidents")
    async def incident(run_id: str, request: Request):
        return await invoke(archive.incident, run_id, await document(request))

    @app.post("/internal/v1/exam/runs/{run_id}/events")
    async def event(run_id: str, request: Request):
        return await invoke(archive.event, run_id, await document(request))

    @app.get("/internal/v1/exam/runs/{run_id}/archive")
    async def read_archive(run_id: str):
        return await invoke(archive.archive, run_id)

    @app.get("/internal/v1/exam/runs/{run_id}/archive/manifest")
    async def read_manifest(run_id: str):
        return await invoke(archive.archive_manifest, run_id)

    @app.get("/internal/v1/exam/runs/{run_id}/archive/frames")
    async def read_frames(run_id: str, sealSha256: str, offset: int = 0, limit: int = 32):
        return await invoke(archive.archive_page, run_id, sealSha256, offset, limit)

    return archive
