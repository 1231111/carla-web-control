"""Cloud controller routes for the sole simulation-runtime host."""
from contextlib import asynccontextmanager
import hmac
import json
import os
from pathlib import Path
import socket
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

if __package__:
    from .application.runtime.fleet_runtime import FleetRuntime
    from .application.runtime.mutation_gate import MutationDenied
    from .interfaces.http.engine_execution_controller import valid_execution_key
else:
    from application.runtime.fleet_runtime import FleetRuntime
    from application.runtime.mutation_gate import MutationDenied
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
        except (ValueError, KeyError, TypeError, RecursionError, MutationDenied) as exc:
            raise HTTPException(409, "fleet command rejected; query by Run ID") from exc
        raise HTTPException(400, "invalid fleet command")
    return api


class RuntimeHost:
    """Lifetime ownership acquired before any auto-connect or native write."""

    def __init__(self, app, carla, gate, gateway_id, host, rpc, auto_start, auto_connect, *, env=None):
        config = os.environ if env is None else env
        self.rpc, self.owner, self.fleet = rpc, None, None
        self.carla = carla
        if config.get("AW_HIL_ENABLE_FLEET") != "1":
            return
        key = config.get("AW_HIL_FLEET_KEY", "")
        directory = config.get("AW_HIL_FLEET_ARCHIVE_DIR", "")
        data = config.get("AISTAR_DATA_DIR", "")
        if (host != "127.0.0.1" or not 24000 <= rpc <= 47996
                or config.get("AW_CLOUD_MODE") != "isolated"
                or auto_start or auto_connect or config.get("AISTAR_RESUME_SESSION_FILE")
                or not directory or not data or Path(directory).resolve() == Path(data).resolve()
                or not valid_execution_key(key) or key == config.get("AW_HIL_CARLA_EXECUTION_KEY")
                or key in [config.get("AW_CLOUD_" + role + "_KEY") for role in ("ADMIN", "TEST", "V1", "V2", "V3", "V4")]):
            raise ValueError("Fleet requires distinct credentials, isolated storage and an isolated empty local RPC")
        # No CARLA client exists until the host has exclusive admission. Both
        # route groups refer to the same gate and engine session identity.
        self.fleet = FleetRuntime(None, carla, directory, key=key, gate=gate, gateway_id=gateway_id)
        if self.fleet.blocked:
            gate.claim("fleet-reconciliation-required")
        app.include_router(create_app(self.fleet, key).router)

    def open(self):
        if self.owner is not None:
            raise RuntimeError("Simulation runtime is already active")
        owner = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                owner.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            owner.bind(("127.0.0.1", self.rpc))
            if self.fleet is not None:
                client = self.carla.Client("127.0.0.1", self.rpc, 2)
                client.set_timeout(5.)
                self.fleet.client = client
            self.owner = owner
        except BaseException:
            owner.close()
            raise

    def close(self):
        if self.fleet is not None:
            self.fleet.cancel.set()
            if self.fleet.thread is not None:
                self.fleet.thread.join()
            self.fleet.client = None
        if self.owner is not None:
            self.owner.close()
            self.owner = None


def main():
    """Translate the legacy CLI. Never launch a second fleet-only writer."""
    import uvicorn

    rpc = int(os.environ["AW_HIL_FLEET_RPC_PORT"])
    port = int(os.environ["AW_HIL_FLEET_PORT"])
    if not 1024 <= port <= 65535 or port in (2000, 8000, 8001, 5173):
        raise ValueError("use an isolated runtime port")
    os.environ.update(AW_HIL_ENABLE_FLEET="1", CARLA_HOST="127.0.0.1", CARLA_PORT=str(rpc),
                      AISTAR_AUTO_START_CARLA="0", AISTAR_AUTO_CONNECT_CARLA="0")
    path = Path(os.environ["AW_HIL_FLEET_ARCHIVE_DIR"]).resolve()
    os.environ.setdefault("AISTAR_DATA_DIR", str(path.with_name(path.name + "-runtime")))
    uvicorn.run("main:app", host="127.0.0.1", port=port, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
