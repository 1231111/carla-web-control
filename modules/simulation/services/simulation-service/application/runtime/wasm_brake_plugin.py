"""Import-free uploaded WASM in one supervised Node process per bound Run."""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import threading
import time

from .braking_contract import CONTRACT_VERSION, validate_braking_input, validate_braking_output

ABI = "aw-hil.brake-wasm/1"
MAX_MODULE_BYTES = 24 * 1024
MAX_REPLY_BYTES = 20 * 1024


class WasmBrakeInvalid(ValueError):
    pass


class WasmBrakeTimeout(TimeoutError):
    pass


def validate_wasm_configuration(plugin):
    fields = {"contractVersion", "transport", "abi", "sha256", "moduleBase64"}
    if (not isinstance(plugin, dict) or set(plugin) != fields or plugin["contractVersion"] != CONTRACT_VERSION
            or plugin["transport"] != "wasm" or plugin["abi"] != ABI
            or not isinstance(plugin["sha256"], str) or re.fullmatch(r"[0-9a-f]{64}", plugin["sha256"]) is None
            or not isinstance(plugin["moduleBase64"], str) or not 0 < len(plugin["moduleBase64"]) <= 32768):
        raise WasmBrakeInvalid("WASM plugin requires the supported ABI, SHA256 and bounded module bytes")
    try:
        raw = base64.b64decode(plugin["moduleBase64"], validate=True)
    except (ValueError, binascii.Error) as exc:
        raise WasmBrakeInvalid("WASM module is not valid base64") from exc
    if (base64.b64encode(raw).decode() != plugin["moduleBase64"] or not 8 <= len(raw) <= MAX_MODULE_BYTES
            or raw[:8] != b"\0asm\x01\0\0\0" or hashlib.sha256(raw).hexdigest() != plugin["sha256"]):
        raise WasmBrakeInvalid("WASM module bytes, size, magic or SHA256 do not match")
    return raw


def _node_binary():
    configured = os.environ.get("AW_HIL_NODE_BINARY")
    candidate = Path(configured) if configured else Path(shutil.which("node") or "")
    if not candidate.is_absolute() or not candidate.is_file():
        raise WasmBrakeInvalid("A trusted installed Node binary is required; set AW_HIL_NODE_BINARY to its absolute path")
    service = Path(__file__).resolve().parents[2]
    import importlib.util
    spec = importlib.util.spec_from_file_location("_aw_simulation_wasm_layout", service / "source_layout.py")
    layout = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(layout)
    workspace = layout.checkout_root() or service
    if not configured and candidate.resolve().is_relative_to(workspace):
        raise WasmBrakeInvalid("Node must resolve to a trusted installation, not this uploaded workspace")
    return str(candidate.resolve())


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result: raise WasmBrakeInvalid("WASM stdio response contains duplicate fields")
        result[key] = value
    return result


class WasmBrakePlugin:
    def __init__(self, plugin, *, prepare_timeout=2.):
        validate_wasm_configuration(plugin)
        self._process = None
        self._closed = False
        self._slot = threading.Lock()
        self._outbox = queue.Queue(maxsize=1)
        self._replies = queue.Queue(maxsize=2)
        self._read_thread = self._write_thread = None
        environment = {key: value for key, value in os.environ.items() if key.upper() not in {"NODE_OPTIONS", "NODE_PATH"}}
        runner = Path(__file__).with_name("wasm") / "brake-node-runner.mjs"
        try:
            self._process = subprocess.Popen([_node_binary(), "--max-old-space-size=64", "--stack-size=512", str(runner)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=environment,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), bufsize=0)
            self._process.stdout = io.BufferedReader(self._process.stdout, buffer_size=8192)
            self._read_thread = threading.Thread(target=self._read, name="wasm-brake-read", daemon=True)
            self._write_thread = threading.Thread(target=self._write, name="wasm-brake-write", daemon=True)
            self._read_thread.start(); self._write_thread.start()
            reply = self._exchange({"kind": "init", "moduleBase64": plugin["moduleBase64"]}, time.monotonic() + prepare_timeout)
            if reply != {"kind": "ready"}: raise WasmBrakeInvalid("Uploaded WASM does not satisfy the brake ABI")
        except BaseException:
            self.close()
            raise

    @classmethod
    def from_snapshot(cls, snapshot):
        plugin = (snapshot.get("params") or {}).get("brakePlugin")
        if not isinstance(plugin, dict) or plugin.get("transport") != "wasm": return None
        return cls(plugin)

    @property
    def process_id(self):
        return self._process.pid if self._process is not None else None

    def _put_reply(self, value):
        try: self._replies.put_nowait(value)
        except queue.Full:
            self._closed = True
            if self._process is not None:
                try: self._process.kill()
                except OSError: pass

    def _read(self):
        try:
            while not self._closed:
                line = self._process.stdout.readline(MAX_REPLY_BYTES + 1)
                if not line or len(line) > MAX_REPLY_BYTES or not line.endswith(b"\n"):
                    raise WasmBrakeInvalid("WASM process returned EOF or oversized response")
                self._put_reply(json.loads(line, object_pairs_hook=_unique))
        except BaseException as exc:
            self._put_reply(exc)

    def _write(self):
        try:
            while not self._closed:
                payload = self._outbox.get()
                if payload is None: return
                view = memoryview(payload)
                while view:
                    written = self._process.stdin.write(view)
                    if not written: raise WasmBrakeInvalid("WASM process stdin closed")
                    view = view[written:]
        except BaseException as exc:
            self._put_reply(exc)

    def _exchange(self, message, deadline):
        if self._closed or self._process is None or self._process.poll() is not None:
            raise WasmBrakeInvalid("WASM process is closed; create a new Run")
        encoded = json.dumps(message, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode() + b"\n"
        if len(encoded) > 1100 * 1024: raise WasmBrakeInvalid("WASM input exceeds bounded stdio capacity")
        if deadline <= time.monotonic(): raise WasmBrakeTimeout("WASM request deadline has expired")
        try:
            self._outbox.put_nowait(encoded)
            reply = self._replies.get(timeout=max(0., deadline - time.monotonic()))
            if time.monotonic() > deadline: raise queue.Empty()
        except (queue.Empty, queue.Full) as exc:
            self.close()
            raise WasmBrakeTimeout("WASM request exceeded its hard deadline; process terminated") from exc
        if isinstance(reply, BaseException):
            self.close()
            raise WasmBrakeInvalid("WASM process failed to return valid JSON") from reply
        if not isinstance(reply, dict) or reply.get("kind") == "error":
            self.close()
            raise WasmBrakeInvalid("WASM module or prediction was rejected")
        return reply

    def __call__(self, request):
        if not self._slot.acquire(blocking=False): raise WasmBrakeInvalid("One WASM request is already in flight; no queue")
        try:
            validate_braking_input(request)
            source = request["source"]
            if not request.get("algorithmVersionId") or any(source.get(key) is None for key in ("gatewayId", "worldId", "runRecordId")):
                raise WasmBrakeInvalid("WASM prediction requires the bound Run and source")
            deadline = time.monotonic() + request["deadlineAt"] - time.time()
            reply = self._exchange({"kind": "predict", "input": request}, deadline)
            if set(reply) != {"kind", "output"} or reply["kind"] != "result":
                raise WasmBrakeInvalid("WASM process returned an invalid message")
            return validate_braking_output(reply["output"], request)
        except BaseException:
            self.close()
            raise
        finally:
            self._slot.release()

    def close(self):
        self._closed = True
        process = self._process
        if process is not None:
            if process.poll() is None:
                try: process.kill()
                except OSError: pass
            try: process.wait(timeout=.2)
            except subprocess.TimeoutExpired: pass
            for pipe in (process.stdin, process.stdout):
                try:
                    if pipe: pipe.close()
                except OSError: pass
        try: self._outbox.put_nowait(None)
        except queue.Full: pass
        current = threading.current_thread()
        for thread in (self._read_thread, self._write_thread):
            if thread is not None and thread is not current: thread.join(.2)
