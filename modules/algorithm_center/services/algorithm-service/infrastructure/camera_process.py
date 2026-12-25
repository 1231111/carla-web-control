"""Own one pinned ONNX worker. Native libraries never enter the HTTP process."""
from __future__ import annotations

from contextlib import suppress
from pathlib import Path
import subprocess
import sys
import time

from cluster_runtime.camera_ipc import (
    _exchange_packet, _receive_packet, _validate_worker_ready, _worker_launch,
)

_WORKER = Path(__file__).resolve().parents[1] / "domain/perception/camera_worker.py"


def remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("Camera deadline elapsed")
    return seconds


class CameraProcess:
    """The application serializes all access, including process shutdown."""

    def __init__(self, profile, threads):
        self.profile = profile
        self.threads = threads
        self._process = self._ready = None

    def ready(self, deadline):
        if self._process is not None and self._process.poll() is None:
            return self._ready
        self.close()
        remaining(deadline)
        command, env = _worker_launch(_WORKER, self.profile.path, self.profile.key, self.threads)
        self._process = subprocess.Popen(
            command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        try:
            handshake, payload = _receive_packet(self._process, remaining(deadline))
            _validate_worker_ready(handshake, self.profile, self.threads)
            if payload:
                raise ValueError("Unexpected camera handshake payload")
            self._ready = handshake
            return handshake
        except Exception:
            self.close()
            raise

    def exchange(self, header, raw, deadline):
        if self._process is None or self._process.poll() is not None:
            raise RuntimeError("Camera handshake required")
        result, preview = _exchange_packet(self._process, header, raw, remaining(deadline))
        if result.get("type") != "result":
            raise RuntimeError("Camera inference failed")
        return result, preview

    def close(self):
        process = self._process
        if process is None:
            return
        try:
            if process.poll() is None:
                with suppress(ProcessLookupError):
                    process.terminate()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=1)
            self._process = self._ready = None
        finally:
            for stream in (process.stdin, process.stdout):
                if stream is not None:
                    with suppress(OSError):
                        stream.close()
