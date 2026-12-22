"""Isolated optional esmini runner; never contacts CARLA."""
from __future__ import annotations

import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import threading
import time
from typing import Any

from .export_contract import EXPORT_CONTRACT, digest_bytes
from .xosc_validation import validate_xosc

MAX_OUTPUT = 512 * 1024


def run_esmini(xosc_bytes: bytes, road_bytes: bytes | None = None, timeout_s: float = 60) -> dict[str, Any]:
    structural = validate_xosc(xosc_bytes)
    if not structural.get("structuralPassed"):
        return {"contract": EXPORT_CONTRACT, "status": "rejected", "passed": False,
                "category": "non-retryable", "checks": structural.get("checks", [])}
    configured = os.environ.get("ESMINI_BIN", "").strip()
    if not configured:
        return {"contract": EXPORT_CONTRACT, "status": "not-configured", "passed": None,
                "category": "non-retryable", "detail": "ESMINI_BIN 未配置，未接入 esmini，不计通过"}
    command = [configured] if Path(configured).is_file() else shlex.split(configured, posix=False)
    executable = Path(command[0])
    if not executable.is_file():
        return {"contract": EXPORT_CONTRACT, "status": "unavailable", "passed": False,
                "category": "non-retryable", "detail": "ESMINI_BIN 不存在或不是文件"}
    try:
        timeout_s = max(1.0, min(float(timeout_s), 120.0))
    except (TypeError, ValueError):
        timeout_s = 60.0
    with tempfile.TemporaryDirectory(prefix="aw-hil-esmini-") as directory:
        root = Path(directory)
        xosc = root / "scene.xosc"
        xosc.write_bytes(xosc_bytes)
        # The XOSC path is already validated as a safe relative path.  A custom
        # road must be staged at that exact path; otherwise esmini would read a
        # missing file and the result would no longer be a meaningful replay.
        if road_bytes is not None:
            import xml.etree.ElementTree as ET
            logic = ET.fromstring(xosc_bytes).find("./RoadNetwork/LogicFile")
            road_path = logic.get("filepath", "") if logic is not None else ""
            if not road_path or road_path.startswith("carla-map/") or ".." in Path(road_path).parts:
                return {"contract": EXPORT_CONTRACT, "status": "rejected", "passed": False,
                        "category": "non-retryable", "detail": "道路路径不是可暂存的相对 XODR 路径"}
            staged = root / Path(road_path)
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(road_bytes)
        args = command + ["--osc", str(xosc), "--headless", "--fixed_timestep", "0.0166666667"]
        stdout_buf, stderr_buf = bytearray(), bytearray()
        output_limit = threading.Event()
        def drain(stream, buffer):
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    return
                if len(buffer) + len(chunk) > MAX_OUTPUT:
                    output_limit.set()
                    return
                buffer.extend(chunk)
        try:
            process = subprocess.Popen(args, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE)
            out_thread = threading.Thread(target=drain, args=(process.stdout, stdout_buf), daemon=True)
            err_thread = threading.Thread(target=drain, args=(process.stderr, stderr_buf), daemon=True)
            out_thread.start(); err_thread.start()
            deadline = time.monotonic() + timeout_s
            while process.poll() is None:
                if output_limit.is_set():
                    process.kill()
                    out_thread.join(2); err_thread.join(2)
                    return {"contract": EXPORT_CONTRACT, "status": "output-limit", "passed": False,
                            "category": "non-retryable", "detail": "esmini 输出超过 512 KiB，进程已终止"}
                if time.monotonic() >= deadline:
                    process.kill(); out_thread.join(2); err_thread.join(2)
                    return {"contract": EXPORT_CONTRACT, "status": "timeout", "passed": False,
                            "category": "retryable", "detail": "esmini 超过有限时限，进程已结束"}
                time.sleep(.02)
            out_thread.join(2); err_thread.join(2)
            if output_limit.is_set():
                return {"contract": EXPORT_CONTRACT, "status": "output-limit", "passed": False,
                        "category": "non-retryable", "detail": "esmini 输出超过 512 KiB，进程已终止"}
            returncode = process.returncode
        except subprocess.TimeoutExpired:
            return {"contract": EXPORT_CONTRACT, "status": "timeout", "passed": False,
                    "category": "retryable", "detail": "esmini 超过有限时限，进程已结束"}
        except OSError as exc:
            return {"contract": EXPORT_CONTRACT, "status": "error", "passed": False,
                    "category": "non-retryable", "detail": str(exc)}
        stdout = bytes(stdout_buf).decode("utf-8", "replace")
        stderr = bytes(stderr_buf).decode("utf-8", "replace")
        return {"contract": EXPORT_CONTRACT, "status": "ran", "passed": returncode == 0,
                "category": "non-retryable" if returncode == 0 else "retryable",
                "exitCode": returncode, "xoscSha256": digest_bytes(xosc_bytes),
                "stdout": stdout, "stderr": stderr}
