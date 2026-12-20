"""Single writer for an isolated CARLA world. No web handler advances a frame."""
from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import threading
import uuid

from .carla_runtime_provider import _settings_equal
from .cloud_fleet import CloudFleet, validate_config
from .cloud_fleet_client import cluster_cloud_configured, verify_cluster_health
from .mutation_gate import MutationGate
from .simulation_runtime import SimulationRuntime, compile_scene

CLOUD = "aw-hil.cloud-control/1"
POLICY = "aw-hil.cooperative/1"


def _encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def digest(data):
    return hashlib.sha256(_encode(data)).hexdigest()


def _save(path, data):
    if path.exists():
        raise FileExistsError(path)
    tmp = path.with_suffix(".pending")
    with tmp.open("xb") as out:
        out.write(_encode(data))
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(path)


def _read(path):
    return json.loads(path.read_bytes())


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def cloud_health():
    if cluster_cloud_configured():
        return verify_cluster_health()
    url = os.environ.get("AW_CLOUD_URL", "")
    match = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})", url)
    _require(match and os.environ.get("AW_CLOUD_MODE") == "isolated", "isolated cloud required")
    tokens = [os.environ.get("AW_CLOUD_" + role + "_KEY", "") for role in ("ADMIN", "TEST", "V1", "V2", "V3", "V4")]
    _require(len(set(tokens)) == 6 and os.getenv("AW_HIL_FLEET_KEY") not in tokens
             and all(re.fullmatch(r"[!-~]{32,4096}", t) for t in tokens),
             "distinct isolated credentials required")
    conn = http.client.HTTPConnection("127.0.0.1", int(match[1]), timeout=2.)
    try:
        conn.request("GET", "/health")
        reply = conn.getresponse()
        _require(reply.status == 200, "cloud unavailable")
        data = json.loads(reply.read(4097))
        _require(isinstance(data, dict) and data.get("status") == "ok" and data.get("mode") == "isolated"
                 and data.get("cloudVersion") == CLOUD and data.get("policyVersion") == POLICY
                 and data.get("productionAccepted") is False, "cloud identity mismatch")
    finally:
        conn.close()


class FleetRuntime:
    def __init__(self, client, carla, directory, *, key, fleet_factory=CloudFleet, health=cloud_health, gate=None, gateway_id=None):
        _require(re.fullmatch(r"[!-~]{32,4096}", key), "missing receipt authentication key")
        self._key = key.encode()
        self.client, self.carla = client, carla
        self.root = Path(directory)
        self.root.mkdir(parents=True, exist_ok=True)
        self.gate = gate or MutationGate(lambda: self.gateway_id)
        self.gateway_id = gateway_id or str(uuid.uuid4())
        self.lock = threading.RLock()
        self.factory, self.health = fleet_factory, health
        self.active = self.thread = None
        self.cancel = threading.Event()
        self.blocked = False
        # An interrupted write cannot be retried after restart. Require reconciliation.
        for path in self.root.iterdir():
            if path.is_dir():
                try:
                    summary = self.read(path.name)
                    if summary.get("restored") is not True:
                        self.blocked = True
                except (ValueError, OSError, KeyError, TypeError):
                    self.blocked = True

    def _mac(self, fields):
        message = ("aw-hil.fleet-receipt/1:" + digest(fields)).encode()
        return hmac.new(self._key, message, "sha256").hexdigest()

    def _source(self):
        self.health()
        version = self.client.get_server_version()
        _require(self.client.get_client_version() == version and re.fullmatch(r"1\.0(?:[.-].+)?", version),
                 "matched CARLA 1.0 client and server required")
        world = self.client.get_world()
        _require(not world.get_settings().synchronous_mode, "existing synchronous owner")
        _require(not any(a.type_id.startswith(("vehicle.", "walker.", "sensor.", "controller."))
                         for a in world.get_actors()), "isolated empty world required")
        road = world.get_map()
        xodr = road.to_opendrive()
        _require(isinstance(xodr, str) and xodr.strip() and self.client.get_world().id == world.id, "map unavailable")
        source = {"nativeName": road.name, "opendriveSha256": hashlib.sha256(xodr.encode()).hexdigest()}
        return world, {"gatewayId": self.gateway_id, "worldId": str(world.id), "map": source,
                       "scenarioVersionId": "fleet-map-" + digest(source),
                       "cloudVersion": CLOUD, "policyVersion": POLICY, "mode": "isolated"}

    def ready(self):
        with self.lock:
            state = self.gate.snapshot()
            _require(not self.blocked and self.active is None and not state["owned"]
                     and not state["legacyInFlight"] and not state["safetyLatched"], "fleet busy or recovery required")
            return {"ready": True, "reason": "", **self._source()[1]}

    def start(self, run_id, snapshot):
        with self.lock:
            _require(type(snapshot) is dict and str(uuid.UUID(run_id)) == run_id and uuid.UUID(run_id).version == 4
                     and not self.blocked and self.active is None,
                     "fleet busy or recovery required")
            _require(digest({k: v for k, v in snapshot.items() if k != "sha256"}) == snapshot["sha256"]
                     and snapshot["schemaVersion"] == "aw-hil.fleet-snapshot/1"
                     and snapshot["mode"] == "multi-vut" and snapshot["productionAccepted"] is False,
                     "invalid fleet snapshot")
            cfg = snapshot["executionConfig"]
            _require(snapshot.get("dynamicsBinding") and snapshot.get("dynamicsResources"),
                     "四车任务未绑定逐车动力学档案，禁止启动（历史任务请重新创建）")
            _require(set(cfg) - {"trafficPlan", "dynamicsBinding"} == {"mode", "executionTarget", "cloudControl", "bsm"}
                     and cfg["mode"] == "multi-vut" and cfg["executionTarget"] == "carla-gateway"
                     and "injection" not in cfg["cloudControl"], "invalid fleet configuration")
            _require(cfg["bsm"] is None or not cluster_cloud_configured(),
                     "cluster cloud forbids BSM injection")
            config = validate_config({**cfg["cloudControl"], "injection": cfg["bsm"]})
            traffic = cfg.get("trafficPlan")
            _require("trafficPlan" not in cfg or isinstance(traffic, dict), "missing traffic plan")
            scene = compile_scene("multi-vut", run_id, snapshot["map"], traffic,
                                  snapshot.get("trafficPlanHash"), snapshot=snapshot)
            path = self.root / run_id
            _require(not path.exists(), "Run identity already reserved, query the original receipt")
            ticket = self.gate.claim(run_id)
            try:
                # Re-read the empty world only after excluding legacy and single-AI writes.
                world, identity = self._source()
                scene.verify_world(identity)
                self.gate.check(ticket)
                path.mkdir()
                _save(path / "binding.json", {"runId": run_id, "simulationSnapshot": snapshot})
                self.active = run_id
                self.cancel.clear()
                self.thread = threading.Thread(target=self._execute,
                                               args=(path, world, config, ticket, scene,
                                                     snapshot["dynamicsResources"]),
                                               name="carla-fleet-" + run_id, daemon=False)
                self.thread.start()
            except BaseException:
                self.active = None
                self.gate.release(ticket)
                raise
            return {"runId": run_id, "state": "RUNNING", "snapshotHash": snapshot["sha256"]}

    def stop(self, run_id):
        with self.lock:
            if self.active == run_id:
                self.cancel.set()
            elif not (self.root / run_id / "seal.json").is_file():
                raise ValueError("unknown fleet execution")
            return {"runId": run_id, "stopRequested": True}

    def _execute(self, path, world, config, ticket, scene, dynamics_resources=None):
        try:
            self._run_owned(path, world, config, ticket, scene, dynamics_resources)
        except BaseException:
            # Admission can be revoked before this thread even enters execution().
            # Keep the lease, retain the unsealed binding and never retry the step.
            import logging
            logging.getLogger(__name__).exception("Runtime stopped with unresolved ownership for %s", path.name)
            with self.lock:
                self.blocked = True
                self.active = None

    def _run_owned(self, path, world, config, ticket, scene, dynamics_resources=None):
        original = fleet = None
        reason, frames, restored, touched = "", [], False, False
        preparation, cleanup = None, None

        def guard():
            self.gate.check(ticket)
            _require(self.client.get_world().id == world.id, "world changed")

        batch = self.client.apply_batch_sync if self.factory is CloudFleet else None
        simulation = SimulationRuntime(scene, world, guard, carla=self.carla, apply_batch=batch)
        with self.gate.execution(ticket):
            try:
                guard()
                original, candidate = world.get_settings(), world.get_settings()
                _require(not original.synchronous_mode and _settings_equal(original, candidate)
                         and candidate is not original, "world settings changed")
                candidate.synchronous_mode = True
                candidate.fixed_delta_seconds = .05
                _save(path / "clock.json", {"beforeSync": original.synchronous_mode,
                      "beforeDelta": original.fixed_delta_seconds, "targetDelta": .05})
                guard()
                touched = True
                simulation.clock.configure(candidate)
                guard()
                _require(_settings_equal(world.get_settings(), candidate), "unconfirmed simulation clock")
                options = ({"apply_batch": batch, "simulation": simulation,
                            "dynamics_resources": dynamics_resources,
                            "server_version": self.client.get_server_version()}
                           if self.factory is CloudFleet else {})
                fleet = self.factory(world, self.carla, config, path.name, check_owner=guard, **options)
                preparation = fleet.prepare()
                _save(path / "prepare.json", preparation)
                for step in range(1, config["steps"] + 1):
                    if self.cancel.is_set():
                        reason = "operator-stop"
                        break
                    guard()
                    row = fleet.step()
                    _require(row["step"] == step and row["frame"] == row["inputFrame"] + 1
                             and (not frames or row["inputFrame"] == frames[-1]["frame"]), "non-contiguous tick")
                    _save(path / f"{step:04}.json", row)
                    frames.append(row)
            except Exception as exc:
                # Never persist transport details, paths or credentials from unexpected exceptions.
                reason = "execution-" + type(exc).__name__
                import logging
                logging.getLogger(__name__).exception("Fleet execution failed at step %s", len(frames) + 1)
            finally:
                clean = fleet is None
                if fleet is not None:
                    try:
                        cleanup = fleet.close()
                        clean = cleanup.get("restored") is True
                    except Exception:
                        clean = False
                try:
                    guard()
                    if touched:
                        simulation.clock.configure(original)
                        guard()
                    restored = clean and (not touched or _settings_equal(original, world.get_settings()))
                    if touched and any(a.type_id.startswith("vehicle.") for a in world.get_actors()):
                        restored = False
                except Exception:
                    restored = False
        if not restored:
            reason = "unconfirmed-cleanup"
        try:
            seal = {"state": "STOPPED" if not reason or reason == "operator-stop" else "FAILED",
                    "reason": reason, "completedSteps": len(frames), "restored": restored,
                    "cleanup": cleanup, "preparation": preparation, "framesSha256": digest(frames),
                    "bindingSha256": digest(_read(path / "binding.json"))}
            binding = _read(path / "binding.json")
            fields = {"runId": path.name, "snapshotHash": binding["simulationSnapshot"]["sha256"], **seal}
            seal["receiptMac"] = self._mac(fields)
            _save(path / "seal.json", {**seal, "sealSha256": digest(seal)})
        except Exception:
            restored = False
        finally:
            with self.lock:
                self.blocked = not restored
                if restored:
                    self.gate.release(ticket)
                self.active = None

    def read(self, run_id):
        _require(str(uuid.UUID(run_id)) == run_id, "invalid Run")
        path = self.root / run_id
        binding = _read(path / "binding.json")
        _require(binding["runId"] == run_id, "invalid Run binding")
        with self.lock:
            sealed = (path / "seal.json").is_file()
            running = self.active == run_id
        result = {"runId": run_id, "snapshotHash": binding["simulationSnapshot"]["sha256"]}
        paths = sorted(path.glob("[0-9][0-9][0-9][0-9].json"))
        if not sealed:
            return {**result, "state": "RUNNING" if running else "UNKNOWN",
                    "reason": "" if running else "recovery-required", "completedSteps": len(paths)}
        seal = _read(path / "seal.json")
        _require(seal.pop("sealSha256") == digest(seal)
                 and (not seal["preparation"] or seal["preparation"] == _read(path / "prepare.json"))
                 and (not seal["restored"] or seal["cleanup"] is None or seal["cleanup"]["restored"] is True),
                 "fleet seal integrity failure")
        tag = seal.pop("receiptMac")
        _require(isinstance(tag, str) and hmac.compare_digest(tag, self._mac({**result, **seal})),
                 "invalid execution receipt")
        rows = [_read(p) for p in paths]
        _require(seal["bindingSha256"] == digest(binding) and seal["completedSteps"] == len(rows)
                 and seal["framesSha256"] == digest(rows), "fleet archive integrity failure")
        return {**result, **seal, "receiptMac": tag, "frames": rows}
