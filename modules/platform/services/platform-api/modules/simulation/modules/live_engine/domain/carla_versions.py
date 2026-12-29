"""Local Windows engine selection. The root BAT owns engine process orchestration."""
from __future__ import annotations

import asyncio
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from modules._shared.locations import SOURCE_ROOT as ROOT

FAMILIES = ("1.0", "0.9")
LOCAL = {"127.0.0.1", "::1", "localhost"}


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["1.0", "0.9"]


def _local_only(request):
    origin = request.headers.get("origin")
    if (not request.client or request.client.host not in LOCAL or request.url.hostname not in LOCAL
            or (origin and urlsplit(origin).hostname not in LOCAL)):
        raise HTTPException(403, "CARLA version switching is available only from the local workstation")


def _manifest():
    if ROOT is None or os.name != "nt" or not (ROOT / "start_all.bat").is_file():
        raise HTTPException(503, "This management service has no local Windows CARLA launcher")
    if str(ROOT) not in sys.path:
        sys.path.append(str(ROOT))
    # This read-only adapter only discovers installed packages and preference.
    from deploy.windows.local_carla_versions import installed_versions
    return installed_versions()


def running_version():
    connection = http.client.HTTPConnection("127.0.0.1", 8001, timeout=1.5)
    try:
        connection.request("GET", "/api/runtime/version")
        response = connection.getresponse()
        if response.status != 200:
            return None
        version = json.loads(response.read(2048)).get("serverVersion")
        return version if isinstance(version, str) and re.fullmatch(r"[0-9]+\.[0-9]+[.\w+\-]*", version) else None
    except (OSError, ValueError, http.client.HTTPException, AttributeError):
        return None
    finally:
        connection.close()


class LocalCarlaVersions:
    def __init__(self):
        self.operation = None
        self.task = None

    def switching(self):
        return self.task is not None and not self.task.done()

    def status(self):
        installed, selected, _ = _manifest()
        return {"versions": [{"version": f, "installed": f in installed} for f in FAMILIES],
                "selectedVersion": selected, "runningVersion": running_version(), "operation": self.operation}

    def submit(self, version, state):
        if self.switching():
            raise HTTPException(409, "A CARLA version switch is already running")
        self.operation = {"state": "switching", "targetVersion": version, "message": "正在准备并验证 CARLA 服务"}
        self.task = asyncio.create_task(self._switch(version, state))

    async def _switch(self, version, state):
        try:
            await asyncio.to_thread(self._launch, version, state)
            message, phase = "已启动并确认引擎版本", "succeeded"
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            message, phase = str(exc), "failed"
        self.operation = {"state": phase, "targetVersion": version, "message": message}

    @staticmethod
    def _launch(version, state):
        if ROOT is None or not (ROOT / "start_all.bat").is_file():
            raise RuntimeError("The standalone management service cannot launch CARLA")
        log = state / "logs/version-switch.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        # BAT alone owns the verified idle reservation and explicit engine switch.
        argv = [str(ROOT / "start_all.bat"), "carla", "--no-browser", "--carla-version", version,
                "--switch-version"]
        with log.open("wb") as output:
            result = subprocess.run(argv, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=output,
                                    stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
                                    shell=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        if result.returncode:
            with log.open("rb") as source:
                source.seek(max(0, log.stat().st_size - 8192))
                lines = source.read().decode("utf-8", "replace").splitlines()
            detail = next((line[7:] for line in reversed(lines) if line.startswith("[ERROR]")), "启动器执行失败")
            raise RuntimeError(detail[:500] + " （logs/version-switch.log）")
        actual = running_version()
        if not actual or not (actual == version or actual.startswith((version + ".", version + "-"))):
            raise RuntimeError("引擎启动后未能通过网关确认目标版本")


local_versions = LocalCarlaVersions()


def create_version_router(envelope, authorize_write, run_active, audit, service=local_versions):
    router = APIRouter(prefix="/api/v1/engine/carla-versions")

    @router.get("")
    async def status():
        try:
            return envelope(await asyncio.to_thread(service.status))
        except (ValueError, OSError) as exc:
            raise HTTPException(503, str(exc)) from None

    @router.post("/select", status_code=202)
    async def select(selection: Selection, request: Request):
        _local_only(request)
        actor = authorize_write(request, "write")
        try:
            installed, selected, state = await asyncio.to_thread(_manifest)
        except (ValueError, OSError) as exc:
            raise HTTPException(503, str(exc)) from None
        if selection.version not in installed:
            raise HTTPException(409, "所选的 CARLA 引擎和配套 Python 客户端尚未安装")
        if run_active():
            raise HTTPException(409, "请先停止当前 Run，再切换 CARLA 版本")
        # There is no await between the Run check, the operation flag and task creation.
        service.submit(selection.version, state)
        audit(actor, "switch", "carla-version", selection.version)
        return envelope({"versions": [{"version": f, "installed": f in installed} for f in FAMILIES],
                         "selectedVersion": selected, "runningVersion": await asyncio.to_thread(running_version),
                         "operation": service.operation})
    return router
