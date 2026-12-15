"""CARLA 1.0 dedicated four-VUT simulation-runtime, local isolated deployments only."""
from contextlib import asynccontextmanager
import hmac
import json
import os
import socket
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

if __package__:
    from .application.runtime.fleet_runtime import FleetRuntime
    from .interfaces.http.engine_execution_controller import valid_execution_key
else:
    from application.runtime.fleet_runtime import FleetRuntime
    from interfaces.http.engine_execution_controller import valid_execution_key


def create_app(runtime, key):
    if not valid_execution_key(key):
        raise ValueError("dedicated execution credential required")

    @asynccontextmanager
    async def lifespan(app):
        yield
        if runtime.thread is not None:
            runtime.cancel.set()
            await run_in_threadpool(runtime.thread.join)

    api = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def authorize(request):
        if (not request.client or request.client.host != "127.0.0.1"
                or len(request.headers.getlist("X-AIStar-Execution-Key")) != 1
                or any(k in ("forwarded", "via", "x-real-ip") or k.startswith("x-forwarded-") for k in request.headers)
                or not hmac.compare_digest(request.headers.get("X-AIStar-Execution-Key", "").encode(), key.encode())):
            raise HTTPException(403, "local execution key required")

    @api.get("/api/engine/fleet/readiness")
    def ready(request: Request):
        authorize(request)
        try:
            return runtime.ready()
        except Exception:
            return {"ready": False, "reason": "需独占空世界、匹配的 CARLA 1.0 和隔离云控服务，或需先核对未完成的运行"}

    @api.get("/api/engine/fleet/{run_id}")
    def read(run_id: uuid.UUID, request: Request):
        authorize(request)
        try:
            return runtime.read(str(run_id))
        except FileNotFoundError as exc:
            raise HTTPException(404, "no confirmed receipt") from exc
        except (ValueError, KeyError, OSError, TypeError) as exc:
            raise HTTPException(409, "invalid archive") from exc

    @api.post("/api/engine/fleet/{run_id}/{action}")
    async def write(run_id: uuid.UUID, action: str, request: Request):
        authorize(request)
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 65536:
                raise HTTPException(413, "oversized command")
            raw.extend(chunk)
        try:
            def unique(pairs):
                result = dict(pairs)
                if len(result) != len(pairs):
                    raise ValueError("duplicate fields")
                return result
            body = json.loads(raw, object_pairs_hook=unique)
            json.dumps(body, allow_nan=False)
            if action == "stop" and body == {}:
                return await run_in_threadpool(runtime.stop, str(run_id))
            if action == "start" and type(body) is dict and set(body) == {"simulationSnapshot"}:
                return await run_in_threadpool(runtime.start, str(run_id), body["simulationSnapshot"])
        except (ValueError, KeyError, TypeError, RecursionError) as exc:
            raise HTTPException(409, "fleet command rejected; query by Run ID") from exc
        raise HTTPException(400, "invalid fleet command")
    return api


def main():
    import carla
    import uvicorn

    rpc = int(os.environ["AW_HIL_FLEET_RPC_PORT"])
    port = int(os.environ["AW_HIL_FLEET_PORT"])
    if (os.environ.get("AW_CLOUD_MODE") != "isolated" or not 24000 <= rpc <= 47996
            or not 1024 <= port <= 65535 or port in (2000, 8000, 8001, 5173)):
        raise ValueError("use dedicated isolated ports, never the workstation RPC")
    # One local simulation owner per isolated RPC port, even across different archive paths.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as owner:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            owner.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        owner.bind(("127.0.0.1", rpc))
        client = carla.Client("127.0.0.1", rpc, 2)
        client.set_timeout(5.)
        engine = FleetRuntime(client, carla, os.environ["AW_HIL_FLEET_ARCHIVE_DIR"],
                              key=os.environ["AW_HIL_FLEET_KEY"])
        app = create_app(engine, os.environ["AW_HIL_FLEET_KEY"])
        uvicorn.run(app, host="127.0.0.1", port=port, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
