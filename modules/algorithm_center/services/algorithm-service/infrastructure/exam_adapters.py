"""Bounded, owned adapter resources. No shell and no hidden fallback algorithm."""
from __future__ import annotations
import importlib.util
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time
import uuid

from cluster_runtime.exam_contracts import MAX_FRAME_BYTES, ContractError, bounded_json
from cluster_runtime.transport import strict_json
from cluster_runtime.hil_evidence import validate_hil_evidence
from .process_limits import WindowsJob, posix_limits, terminate_group

class AdapterError(RuntimeError):
    def __init__(self, code, detail):
        self.code, self.detail = code, detail
        super().__init__(code + ": " + detail)

class AdapterBlocked(AdapterError):
    pass

class ProcessAdapter:
    """One long-lived NDJSON child, bounded stdout, one same-frame call at a time."""
    def __init__(self, registration, *, command=None):
        self.registration = registration
        transport = registration["transport"]
        self.command = command or transport["command"]
        self.process = None
        self.responses = queue.Queue(maxsize=2)
        self.lock = threading.Lock()
        self.closed = False
        self._job = None

    def start(self):
        if self.closed: raise AdapterError("offline", "adapter has been released")
        if self.process is not None: return
        cwd = self.registration["transport"].get("cwd")
        # Candidate processes do not inherit service credentials or private endpoint settings.
        allowed = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LOCALAPPDATA", "LANG", "LC_ALL"}
        environment = {k: v for k, v in os.environ.items() if k.upper() in allowed}
        environment.update(PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
        try:
            self.process = subprocess.Popen(self.command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, bufsize=0, shell=False, env=environment,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                start_new_session=os.name != "nt", preexec_fn=posix_limits(self.registration["resource"]) if os.name != "nt" else None)
            if os.name == "nt": self._job = WindowsJob(self.process, self.registration["resource"])
        except OSError as exc:
            self.close()
            raise AdapterBlocked("process_unavailable", type(exc).__name__) from exc
        threading.Thread(target=self._read, daemon=True, name="exam-algorithm-stdout").start()

    def _read(self):
        try:
            while not self.closed:
                raw = self.process.stdout.readline(MAX_FRAME_BYTES + 2)
                if not raw:
                    value = AdapterError("crashed", "algorithm process closed stdout")
                elif len(raw) > MAX_FRAME_BYTES or not raw.endswith(b"\n"):
                    value = AdapterError("output_too_large", "bounded newline-delimited JSON required")
                else:
                    try: value = strict_json(raw)
                    except ValueError: value = AdapterError("invalid_output_json", "strict JSON required")
                try: self.responses.put_nowait(value)
                except queue.Full:
                    self.close()
                    return
                if isinstance(value, AdapterError): return
        except (OSError, ValueError):
            try: self.responses.put_nowait(AdapterError("offline", "stdout unavailable"))
            except queue.Full: pass

    def exchange(self, frame, timeout):
        if not self.lock.acquire(blocking=False): raise AdapterError("adapter_busy", "one outstanding frame per slot")
        try:
            self.start()
            if self.process.poll() is not None: raise AdapterError("crashed", "algorithm exited")
            if not self.responses.empty(): raise AdapterError("unsolicited_output", "reply preceded request")
            raw = bounded_json(frame) + b"\n"
            # A dedicated writer avoids a blocked child's full stdin defeating the frame deadline.
            errors = []
            done = threading.Event()
            def write():
                try:
                    self.process.stdin.write(raw)
                    self.process.stdin.flush()
                except (OSError, ValueError) as exc: errors.append(exc)
                finally: done.set()
            end = time.monotonic() + timeout
            threading.Thread(target=write, daemon=True, name="exam-algorithm-stdin").start()
            if not done.wait(max(0, end - time.monotonic())): raise AdapterError("timeout", "input write deadline")
            if errors: raise AdapterError("crashed", "algorithm stdin closed")
            try: response = self.responses.get(timeout=max(0, end - time.monotonic()))
            except queue.Empty: raise AdapterError("timeout", "algorithm reply deadline") from None
            if isinstance(response, AdapterError): raise response
            return response
        finally:
            self.lock.release()

    def close(self):
        self.closed = True
        process = self.process
        if process is None: return
        if process.poll() is None:
            terminate_group(process)
            try: process.wait(timeout=2)
            except subprocess.TimeoutExpired: pass
        if self._job is not None:
            self._job.close(); self._job = None
        for stream in (process.stdin, process.stdout):
            if stream is not None:
                try: stream.close()
                except OSError: pass

class GrpcAdapter:
    """Generic unary JSON protobuf-free wire on a fixed versioned gRPC method."""
    METHOD = "/aw_hil.exam.v1.Algorithm/Infer"
    def __init__(self, registration):
        self.registration, self.channel = registration, None

    def start(self):
        if importlib.util.find_spec("grpc") is None: raise AdapterBlocked("grpc_unavailable", "grpcio is not installed")
        import grpc
        t = self.registration["transport"]
        paths = [Path(t.get(k, "")) for k in ("caFile", "certFile", "keyFile", "tokenFile")]
        if not all(p.is_absolute() and p.is_file() for p in paths):
            raise AdapterBlocked("grpc_credentials_missing", "explicit mTLS and token files required")
        token = paths[3].read_text(encoding="ascii").strip()
        if len(token) < 32: raise AdapterBlocked("grpc_credentials_invalid", "service credential too short")
        creds = grpc.ssl_channel_credentials(paths[0].read_bytes(), paths[2].read_bytes(), paths[1].read_bytes())
        self.channel = grpc.secure_channel(t["target"], creds, options=[("grpc.max_send_message_length", MAX_FRAME_BYTES),
            ("grpc.max_receive_message_length", MAX_FRAME_BYTES), ("grpc.enable_http_proxy", 0)])
        self.rpc = self.channel.unary_unary(self.METHOD, request_serializer=bounded_json, response_deserializer=strict_json)
        self.metadata = (("authorization", "Bearer " + token), ("x-aw-exam-version", "aw-hil.exam/1"))

    def exchange(self, frame, timeout):
        if self.channel is None: self.start()
        import grpc
        try: return self.rpc(frame, timeout=timeout, metadata=self.metadata, wait_for_ready=False)
        except grpc.RpcError as exc:
            raise AdapterError("grpc_" + exc.code().name.lower(), "remote inference not confirmed") from None

    def close(self):
        if self.channel is not None: self.channel.close(); self.channel = None

class ContainerAdapter(ProcessAdapter):
    """Container receives the same NDJSON contract, immutable image digest, no network."""
    def __init__(self, registration):
        self.name = "aw-hil-exam-" + registration["id"] + "-" + uuid.uuid4().hex
        self.docker = shutil.which("docker")
        if self.docker is None: raise AdapterBlocked("container_unavailable", "Docker CLI is absent")
        r, t = registration["resource"], registration["transport"]
        command = [self.docker, "run", "--rm", "-i", "--name", self.name, "--network", "none", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64",
            "--memory", str(r["memoryMb"]) + "m", "--cpus", str(r["cpuCores"]), t["image"], *t.get("args", [])]
        super().__init__(registration, command=command)

    def start(self):
        try:
            probe = subprocess.run([self.docker, "info", "--format", "{{.ServerVersion}}"], capture_output=True,
                timeout=3, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except (OSError, subprocess.TimeoutExpired): raise AdapterBlocked("container_unavailable", "Docker daemon not available") from None
        if probe.returncode: raise AdapterBlocked("container_unavailable", "Docker daemon not available")
        # Never pull an image as a side effect of health checking.
        image = subprocess.run([self.docker, "image", "inspect", self.registration["transport"]["image"]],
            capture_output=True, timeout=3, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        if image.returncode: raise AdapterBlocked("container_image_missing", "immutable image must already be installed")
        super().start()

    def close(self):
        super().close()
        if self.docker:
            try: subprocess.run([self.docker, "rm", "-f", "-v", self.name], capture_output=True, timeout=3,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            except (OSError, subprocess.TimeoutExpired): pass

class HilAdapter:
    """Only the checked independent HIL gateway, never a direct controller route."""
    PREFIX = "/internal/v1/hil"
    def __init__(self, registration):
        self.registration, self.endpoint, self.session = registration, None, None
        self._hardware_evidence = None
        self.hardware_binding = None

    def take_hardware_evidence(self):
        value,self._hardware_evidence=self._hardware_evidence,None
        return value

    def start(self):
        if self.endpoint is not None: return
        import ssl
        from cluster_runtime.transport import Endpoint
        t = self.registration["transport"]
        paths = [Path(t[k]) for k in ("caFile", "certFile", "keyFile", "tokenFile")]
        if not all(p.is_file() for p in paths): raise AdapterBlocked("hil_credentials_missing", "HIL gateway mTLS/token unavailable")
        try:
            context = ssl.create_default_context(cafile=str(paths[0]))
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(str(paths[1]), str(paths[2]))
            self.endpoint = Endpoint(t["url"], context, paths[3].read_text(encoding="ascii").strip())
        except (OSError, ValueError): raise AdapterBlocked("hil_gateway_unavailable", "HIL gateway credentials invalid") from None

    def check(self):
        self.start()
        t = self.registration["transport"]
        try:
            self.endpoint.verify("hil-gateway")
            device = self.endpoint.json("GET", self.PREFIX + "/devices/" + t["deviceId"])
            if (device.get("configurationHash") != t["deviceConfigurationHash"]
                    or device.get("configuration", {}).get("mappingVersion") != t["mappingVersion"]):
                raise AdapterBlocked("hil_version_mismatch", "device firmware/software/mapping snapshot differs")
            checked = self.endpoint.json("POST", self.PREFIX + "/devices/" + t["deviceId"] + "/check", {})
            result = checked.get("check") or {}
            if checked.get("state") != "ready" or result.get("status") != "ready" or result.get("fixtureOnly") is not False:
                raise AdapterBlocked("hil_device_not_ready", "real device power, heartbeat, signal readback and interlock not confirmed")
            maps=self.endpoint.json("GET",self.PREFIX+"/signal-maps")
            matches=[m for m in maps.get("signalMaps",[]) if m.get("version")==t["mappingVersion"]]
            from cluster_runtime.exam_contracts import canonical_hash
            if (len(matches)!=1 or matches[0].get("sha256")!=canonical_hash({"version":matches[0]["version"],"signals":matches[0]["signals"]})):
                raise AdapterBlocked("hil_mapping_mismatch","exact immutable registered signal map is unavailable")
            self.hardware_binding={"deviceId":t["deviceId"],"deviceConfigurationHash":t["deviceConfigurationHash"],
                "mappingVersion":t["mappingVersion"],"mappingSha256":matches[0]["sha256"]}
            self.signal_mapping=matches[0]
            return {**self.hardware_binding,"fixtureOnly":False}
        except AdapterBlocked: raise
        except (OSError, ValueError, ConnectionError): raise AdapterBlocked("hil_gateway_unavailable", "checked HIL gateway unavailable") from None

    def prepare_run(self, run_id):
        self.check(); t = self.registration["transport"]
        try:
            bound = self.endpoint.json("POST", self.PREFIX + "/devices/" + t["deviceId"] + "/bind", {"runId": run_id})
            if (bound.get("runId")!=run_id or bound.get("deviceId")!=t["deviceId"]
                    or bound.get("configurationHash")!=t["deviceConfigurationHash"] or bound.get("mappingVersion")!=t["mappingVersion"]):
                raise AdapterBlocked("hil_bind_mismatch","gateway session does not match frozen device and Run")
            self.session = bound["id"]
        except (OSError, ValueError, KeyError, ConnectionError): raise AdapterBlocked("hil_bind_failed", "qualified device Run binding not confirmed") from None

    def exchange(self, frame, timeout):
        self.start(); t = self.registration["transport"]
        self._hardware_evidence=None
        if frame["runId"] == "health-fixture": raise AdapterBlocked("hil_fixture_forbidden", "never send software health data to physical hardware")
        try:
            if self.session is None:
                self.prepare_run(frame["runId"])
            # Receipt-only grace includes the gateway's bounded emergency ACK
            # attempt. The registry's immutable overall candidate deadline
            # still rejects late successful control outputs.
            reply = self.endpoint.json("POST", self.PREFIX + "/sessions/" + self.session + "/frame", frame, timeout=min(30., timeout+.2))
            evidence=validate_hil_evidence(reply.get("hardwareEvidence"),frame,binding=self.hardware_binding,session_id=self.session)
            if evidence["mappingSha256"]!=self.hardware_binding["mappingSha256"]:
                raise AdapterError("hil_mapping_mismatch","hardware frame mapping digest differs from checked immutable map")
            if evidence["status"]!=reply.get("status"):
                raise AdapterError("hil_evidence_mismatch","gateway status and retained evidence differ")
            self._hardware_evidence=evidence
            if reply.get("status") != "ok" or not isinstance(reply.get("output"), dict): raise AdapterError("hil_frame_rejected", "hardware frame failed; safe stop required")
            if (reply.get("monitoring")!=evidence["monitoring"] or reply.get("mappingSha256")!=evidence["mappingSha256"]
                    or reply.get("configurationHash")!=evidence["configurationHash"]):
                raise AdapterError("hil_evidence_mismatch","gateway monitoring or frozen signal mapping differs")
            for signal in self.signal_mapping['signals']:
                if signal['direction']!='from-device':continue
                value=evidence['outputSignals'].get(signal['name'])
                if type(value)not in(int,float)or signal['scale']==0:
                    raise AdapterError('hil_evidence_mismatch','mapped output signal absent')
                expected=(value-signal['offset'])/signal['scale']
                actual=reply['output'].get('control',{}).get(signal['field'])
                if type(actual)not in(int,float)or abs(actual-expected)>1e-6:
                    raise AdapterError('hil_evidence_mismatch','raw device signal does not match returned control')
            return reply["output"]
        except AdapterError: raise
        except (OSError, ValueError, KeyError, ConnectionError): raise AdapterError("hil_offline", "hardware gateway frame not confirmed") from None

    def close(self):
        if self.endpoint is not None:
            if self.session is not None:
                try: self.endpoint.json("POST", self.PREFIX + "/sessions/" + self.session + "/release", {}, timeout=.5)
                except (OSError, ValueError, ConnectionError): pass
            self.endpoint.close()
        self.session, self.endpoint = None, None

def make_adapter(registration):
    kind = registration["transport"]["kind"]
    return {"process": ProcessAdapter, "grpc": GrpcAdapter, "container": ContainerAdapter, "hil": HilAdapter}[kind](registration)
