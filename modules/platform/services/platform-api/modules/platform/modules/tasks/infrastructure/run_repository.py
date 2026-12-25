"""Append-only unified Run catalogue. No simulator handles and no edits to source archives."""
from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
import uuid

from modules.platform.modules.tasks.domain.execution_preflight import content_hash
from modules.platform.modules.system.api.ports import management_store as _port_system_management_store
default_management_dir = _port_system_management_store.default_management_dir


_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks(task_id TEXT PRIMARY KEY, task_sha TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
    run_id TEXT PRIMARY KEY, task_id TEXT REFERENCES tasks, mode TEXT NOT NULL,
    state TEXT NOT NULL, snapshot_sha TEXT NOT NULL, archive_sha TEXT NOT NULL, manifest_sha TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS task_runs ON runs(task_id);
CREATE TABLE IF NOT EXISTS assets(
    run_id TEXT NOT NULL REFERENCES runs, ordinal INTEGER NOT NULL, kind TEXT NOT NULL,
    asset_id TEXT, version TEXT, sha256 TEXT NOT NULL, PRIMARY KEY(run_id,ordinal));
CREATE TABLE IF NOT EXISTS frames(
    run_id TEXT NOT NULL REFERENCES runs, frame INTEGER NOT NULL, step INTEGER NOT NULL,
    simulation_time REAL NOT NULL, object_sha TEXT NOT NULL,
    PRIMARY KEY(run_id,frame), UNIQUE(run_id,step));
CREATE TABLE IF NOT EXISTS sensor_archives(
    run_id TEXT PRIMARY KEY REFERENCES runs, manifest_sha TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sensor_samples(
    run_id TEXT NOT NULL REFERENCES sensor_archives, kind TEXT NOT NULL,
    frame INTEGER NOT NULL, object_sha TEXT NOT NULL, PRIMARY KEY(run_id,kind,frame),
    FOREIGN KEY(run_id,frame) REFERENCES frames);
CREATE TABLE IF NOT EXISTS events(
    run_id TEXT NOT NULL, frame INTEGER NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('events','alerts')),
    ordinal INTEGER NOT NULL, message TEXT NOT NULL, PRIMARY KEY(run_id,frame,kind,ordinal),
    FOREIGN KEY(run_id,frame) REFERENCES frames);
CREATE INDEX IF NOT EXISTS event_index ON events(run_id,kind,frame);
CREATE TABLE IF NOT EXISTS evaluations(
    evaluation_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs, object_sha TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS run_evaluations ON evaluations(run_id);
CREATE TABLE IF NOT EXISTS metrics(
    evaluation_id TEXT NOT NULL REFERENCES evaluations, ordinal INTEGER NOT NULL,
    metric_id TEXT NOT NULL, value_json TEXT NOT NULL, PRIMARY KEY(evaluation_id,ordinal));
CREATE INDEX IF NOT EXISTS metric_index ON metrics(metric_id);
PRAGMA user_version=1;
"""


def _require(ok, reason):
    if not ok:
        raise ValueError("Run repository: " + reason)


def _encode(value):
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def _page(offset, limit):
    _require(type(offset) is int and 0 <= offset < 2**53 and type(limit) is int and 1 <= limit <= 500,
             "invalid pagination")


def _identifier(run_id):
    _require(type(run_id) is str and str(uuid.UUID(run_id)) == run_id, "invalid Run ID")
    return run_id


class _Objects:
    """Atomic no-replace publication on local NTFS/POSIX filesystems."""

    def __init__(self, directory, suffix=".json"):
        self.directory, self.suffix = directory, suffix

    def path(self, sha):
        _require(type(sha) is str and re.fullmatch(r"[0-9a-f]{64}", sha), "invalid object key")
        path = self.directory / sha[:2] / (sha + self.suffix)
        _require(not path.parent.is_symlink() and not path.is_symlink(), "unexpected object link")
        return path

    def put(self, value):
        return self.put_bytes(_encode(value))

    def put_bytes(self, payload):
        digest = hashlib.sha256(payload).hexdigest()
        target = self.path(digest)
        if target.exists():
            self.verify(digest)
            return digest
        target.parent.mkdir(exist_ok=True, parents=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temp:
            pending = Path(temp.name)
            try:
                temp.write(payload)
                temp.flush()
                os.fsync(temp.fileno())
            except BaseException:
                temp.close()
                pending.unlink(missing_ok=True)
                raise
        try:
            try:
                os.link(pending, target)
            except FileExistsError:
                self.verify(digest)
            if os.name != "nt":
                fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        finally:
            pending.unlink(missing_ok=True)
        return digest

    def verify(self, sha):
        try:
            with self.path(sha).open("rb") as handle:
                actual = hashlib.file_digest(handle, "sha256").hexdigest()
        except FileNotFoundError as exc:
            raise ValueError("Run object missing") from exc
        _require(actual == sha, "object checksum mismatch")

    def fetch(self, sha):
        return json.loads(self.read_bytes(sha))

    def read_bytes(self, sha):
        try:
            raw = self.path(sha).read_bytes()
        except FileNotFoundError as exc:
            raise ValueError("Run object missing") from exc
        _require(hashlib.sha256(raw).hexdigest() == sha, "object checksum mismatch")
        return raw


def _single(replay, task):
    from modules.data_storage.modules.replay.api.ports import carla_run_archive as _port_replay_carla_run_archive
    task_replay_summary = _port_replay_carla_run_archive.task_replay_summary
    from modules.simulation.api.ports import dynamics_evidence as _port_simulation_dynamics_evidence
    validate_replay_dynamics = _port_simulation_dynamics_evidence.validate_replay_dynamics
    from modules.simulation.api.ports import carla_collision_evidence as _port_simulation_carla_collision_evidence
    native_collision_count = _port_simulation_carla_collision_evidence.native_collision_count
    from modules.platform.modules.tasks.contracts.simulation_snapshot import task_configuration
    snap = replay["simulationSnapshot"]
    _require(snap["mode"] == "single-ai", "expected single-AI snapshot")
    summary = task_replay_summary(replay)
    validate_replay_dynamics(replay)
    parts = snap["components"]
    frozen = parts["task"]
    run_id = _identifier(replay["runId"])
    if task is not None:
        _require(task["id"] == frozen["id"] and content_hash(task_configuration(task)) == frozen["sha256"],
                 "task configuration differs from Run")
        if "runIds" in task:
            _require(run_id in task["runIds"], "task does not own Run")
        if task.get("runSnapshotHashes"):
            _require(task["runSnapshotHashes"].get(run_id) == snap["sha256"], "task binding mismatch")
    recording = replay["recording"]
    _require(not replay["events"] or native_collision_count(recording, replay["events"]) is not None,
             "unconfirmed collision event")
    assets = [{k: row[k] for k in ("kind", "id", "version", "sha256")}
              for row in [*parts.values(), *parts["resources"]["value"]] if row["value"] is not None]
    frames = sorted(replay["frames"] + replay["unrenderableFrames"], key=lambda r: r["recordedFrame"]["frame"])
    return (run_id, summary["taskId"], frozen["value"], snap, replay["terminalState"], assets, frames)


def _fleet(record, task):
    from modules.platform.modules.tasks.domain.fleet_evidence import evaluate, verify_snapshot
    from modules.platform.modules.tasks.domain.fleet_runs import verify_receipt
    run_id, snap, archive = _identifier(record["runId"]), record["simulationSnapshot"], record["archive"]
    verify_snapshot(snap, task)
    verify_receipt(archive)
    _require(record["id"] == run_id and record["taskId"] == task["id"] and task["runIds"] == [run_id]
             and task["runSnapshotHashes"][run_id] == snap["sha256"] and record["productionAccepted"] is False
             and record["state"] == archive["state"] and record["completedSteps"] == archive["completedSteps"]
             and content_hash(record["report"]) == content_hash(evaluate(run_id, snap, archive)),
             "unverified fleet receipt")
    assets = [{"kind": kind, "id": identifier, "version": None, "sha256": content_hash(data)}
              for kind, identifier, data in (
                  ("map", snap["scenarioVersionId"], snap["map"]),
                  ("cloudControl", snap["executionConfig"]["cloudControl"]["cloudVersion"],
                   snap["executionConfig"]["cloudControl"]),
                  ("bsm", None, snap["executionConfig"]["bsm"]),
                  ("traffic", None, snap["executionConfig"].get("trafficPlan")),
                  ("evaluation", snap["evaluation"]["id"], snap["evaluation"])) if data is not None]
    return run_id, task["id"], snap, snap, record["state"], assets, archive["frames"]


def _timeline(archive, frames, fleet, objects):
    collisions = defaultdict(list)
    if not fleet:
        for event in archive["events"]:
            collisions[event["frame"]].append(event["message"])
    result = []
    for row in frames:
        native = row if fleet else row["recordedFrame"]
        frame = native["frame"]
        step = row["step"] if fleet else frame - archive["recording"]["start"]["frame"]
        events, alerts = collisions.pop(frame, []), list(row["alerts"]) if fleet else []
        if fleet and row.get("injection"):
            event = row["injection"]
            events.append(f"{event['vutId']}.injection.{event['kind']}")
        if not fleet:
            sensor = ((row.get("algorithmStep") or {}).get("observation") or {}).get("sensorAlgorithm") or {}
            if sensor.get("fault"):
                events.append("sensor.fault")
            if sensor.get("state") == "safe-stop":
                alerts.append("sensor.safe-stop")
        for actor in (row.get("trafficFrame") or {}).get("actors", []):
            if actor["active"]:
                events.append(f"{actor['id']}.{actor['behavior']}")
        result.append({"frame": frame, "step": step, "simulationTime": native["simulationTime"],
                       "objectSha256": objects.put(row), "events": events, "alerts": alerts})
    _require(not collisions, "event without an observed frame")
    return result


def _pack_asset(row):
    return row["kind"], json.dumps(row["id"]), json.dumps(row["version"]), row["sha256"]


def _metrics(evaluation):
    rows = evaluation["metrics"]
    _require(type(rows) is list and all(type(m) is dict and type(m.get("metricId")) is str
             and "value" in m for m in rows), "invalid metric array")
    return [(i, m["metricId"], _encode(m["value"]).decode()) for i, m in enumerate(rows)]


class RunRepository:
    """Content-addressed objects first, atomic relational publication last.

    A Run and its timeline are immutable. Later evaluation IDs may only append.
    Every read compares the relational projection with the committed manifest.
    """

    def __init__(self, directory=None):
        self.directory = Path(directory) if directory else default_management_dir() / "run-repository"
        self.database = self.directory / "runs.sqlite3"
        self.objects = _Objects(self.directory / "objects")
        self.binary = _Objects(self.directory / "objects", ".bin")
        self._ready = False
        self._guard = threading.Lock()

    @contextmanager
    def _session(self, *, write=False):
        db = None
        try:
            self.directory.mkdir(exist_ok=True, parents=True)
            db = sqlite3.connect(self.database, timeout=15, isolation_level=None)
            with self._guard:
                if not self._ready:
                    _require(db.execute("PRAGMA user_version").fetchone()[0] in (0, 1), "unknown database schema")
                    db.execute("PRAGMA journal_mode=WAL")
                    db.executescript(_SCHEMA)
                    self._ready = True
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except sqlite3.Error as exc:
            raise OSError("Run repository database unavailable") from exc
        finally:
            if db is not None:
                db.close()  # Rolls back uncommitted work.

    def ingest_single(self, replay, *, task=None, evaluation=None):
        return self._ingest(replay, task, evaluation, False)

    def ingest_fleet(self, record, task, *, evaluation=None):
        return self._ingest(record, task, evaluation, True)

    def _ingest(self, source, task, evaluation, fleet):
        try:
            # Validate exactly what is persisted, independent of subsequent caller mutations.
            archive = json.loads(_encode(source))
            details = (_fleet if fleet else _single)(archive, task)
            run_id, task_id, frozen, snap, state, assets, rows = details
            task_sha = self.objects.put(frozen) if task_id else None
            if task_id is not None:
                _require(type(task_id) is str and task_id and frozen["id" if not fleet else "taskId"] == task_id,
                         "inconsistent task identity")
            frames = _timeline(archive, rows, fleet, self.objects)
            descriptor = {"runId": run_id, "taskId": task_id, "mode": snap["mode"], "state": state,
                          "snapshotSha256": snap["sha256"], "archiveSha256": self.objects.put(archive),
                          "frameCount": len(rows), "eventCount": sum(len(r["events"]) for r in frames),
                          "alertCount": sum(len(r["alerts"]) for r in frames),
                          "productionAccepted": False, "assets": assets}
            manifest = self.objects.put({"summary": descriptor, "frames": frames, "taskSha": task_sha})
            reports = []
            if fleet:
                report = archive["report"]
                reports.append({"id": "fleet/" + run_id, "runId": run_id,
                                "metrics": [{"metricId": f"{v['vutId']}.{k}", "value": v[k]}
                                            for v in report["vehicles"] for k in ("distanceM", "speedRmseMps")]})
            if evaluation is not None:
                evaluation = json.loads(_encode(evaluation))
                _require(type(evaluation["id"]) is str and evaluation["id"]
                         and evaluation["runId"] == run_id and evaluation.get("taskId", task_id) == task_id
                         and evaluation.get("productionAccepted", False) is False
                         and (evaluation.get("capabilityEvidence") or {}).get("simulationSnapshotHash") == snap["sha256"],
                         "unbound evaluation")
                reports.append(evaluation)
            evidence = [(e["id"], self.objects.put(e), _metrics(e)) for e in reports]
            with self._session(write=True) as db:
                old = db.execute("SELECT manifest_sha FROM runs WHERE run_id=?", (run_id,)).fetchone()
                if old:
                    _require(old[0] == manifest, "Run already has different immutable evidence")
                else:
                    if task_id:
                        db.execute("INSERT OR IGNORE INTO tasks VALUES(?,?)", (task_id, task_sha))
                    db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?)",
                               (run_id, task_id, snap["mode"], state, snap["sha256"], descriptor["archiveSha256"], manifest))
                    db.executemany("INSERT INTO assets VALUES(?,?,?,?,?,?)",
                                   [(run_id, i, *_pack_asset(row)) for i, row in enumerate(assets)])
                    db.executemany("INSERT INTO frames VALUES(?,?,?,?,?)",
                                   [(run_id, r["frame"], r["step"], r["simulationTime"], r["objectSha256"]) for r in frames])
                    db.executemany("INSERT INTO events VALUES(?,?,?,?,?)",
                                   [(run_id, *e) for e in self._events(frames)])
                for key, digest, metrics in evidence:
                    old = db.execute("SELECT run_id, object_sha FROM evaluations WHERE evaluation_id=?", (key,)).fetchone()
                    if old:
                        _require(old == (run_id, digest), "evaluation already has different immutable evidence")
                    else:
                        db.execute("INSERT INTO evaluations VALUES(?,?,?)", (key, run_id, digest))
                        db.executemany("INSERT INTO metrics VALUES(?,?,?,?)", [(key, *m) for m in metrics])
                return self._checked(db, run_id)[0]
        except (KeyError, AttributeError, TypeError, IndexError, OverflowError) as exc:
            raise ValueError("Run repository: incomplete or invalid source evidence") from exc

    @staticmethod
    def _events(frames):
        return [(row["frame"], kind, i, message) for row in frames
                for kind in ("alerts", "events") for i, message in enumerate(row[kind])]

    def _checked(self, db, run_id):
        result = db.execute("SELECT task_id,mode,state,snapshot_sha,archive_sha,manifest_sha FROM runs WHERE run_id=?",
                            (_identifier(run_id),)).fetchone()
        if result is None:
            raise KeyError(run_id)
        doc = self.objects.fetch(result[-1])
        summary, frames = doc["summary"], doc["frames"]
        keys = ("taskId", "mode", "state", "snapshotSha256", "archiveSha256")
        _require(summary["runId"] == run_id and tuple(summary[k] for k in keys) == result[:-1], "Run index drift")
        self.objects.verify(summary["archiveSha256"])
        if summary["taskId"]:
            binding = db.execute("SELECT task_sha FROM tasks WHERE task_id=?", (summary["taskId"],)).fetchone()
            _require(binding == (doc["taskSha"],), "task index drift")
            self.objects.verify(doc["taskSha"])
        assets = db.execute("SELECT ordinal,kind,asset_id,version,sha256 FROM assets WHERE run_id=? ORDER BY ordinal",
                            (run_id,)).fetchall()
        _require(assets == [(i, *_pack_asset(a)) for i, a in enumerate(summary["assets"])], "asset index drift")
        rows = db.execute("SELECT frame,step,simulation_time,object_sha FROM frames WHERE run_id=? ORDER BY frame",
                          (run_id,)).fetchall()
        _require(rows == [(f["frame"], f["step"], f["simulationTime"], f["objectSha256"]) for f in frames],
                 "frame index drift")
        events = db.execute("SELECT frame,kind,ordinal,message FROM events WHERE run_id=? ORDER BY frame,kind,ordinal",
                            (run_id,)).fetchall()
        _require(events == self._events(frames), "event index drift")
        metrics = []
        for key, digest in db.execute("SELECT evaluation_id,object_sha FROM evaluations WHERE run_id=? ORDER BY rowid",
                                      (run_id,)):
            report = self.objects.fetch(digest)
            indexed = db.execute("SELECT ordinal,metric_id,value_json FROM metrics WHERE evaluation_id=? ORDER BY ordinal",
                                 (key,)).fetchall()
            _require(report["runId"] == run_id and report["id"] == key and _metrics(report) == indexed, "metric index drift")
            metrics.extend(dict(m, evaluationId=key) for m in report["metrics"])
        return dict(summary, metrics=metrics), frames

    def summary(self, run_id):
        with self._session() as db:
            return self._checked(db, run_id)[0]

    def runs(self, task_id=None, offset=0, limit=100):
        _page(offset, limit)
        where, args = (" WHERE task_id=?", (task_id,)) if task_id is not None else ("", ())
        with self._session() as db:
            total = db.execute("SELECT count(*) FROM runs" + where, args).fetchone()[0]
            ids = db.execute("SELECT run_id FROM runs" + where + " ORDER BY rowid DESC LIMIT ? OFFSET ?",
                             (*args, limit, offset)).fetchall()
            return {"total": total, "offset": offset, "runs": [self._checked(db, row[0])[0] for row in ids]}

    def timeline(self, run_id, offset=0, limit=100):
        _page(offset, limit)
        with self._session() as db:
            summary, frames = self._checked(db, run_id)
            page = frames[offset:offset + limit]
            for item in page:
                self.objects.verify(item["objectSha256"])
            return {"runId": run_id, "mode": summary["mode"], "total": len(frames), "offset": offset, "frames": page}

    def frame(self, run_id, frame):
        return self.frame_evidence(run_id, frame)[1]

    def frame_evidence(self, run_id, frame):
        """Return the verified binding and frame together in one read transaction."""
        from modules.platform.modules.resource_library.api.ports import sensor_objects as _port_resource_library_sensor_objects
        verify_manifest = _port_resource_library_sensor_objects.verify_manifest
        _require(type(frame) is int and 0 <= frame < 2**53, "invalid native frame")
        with self._session() as db:
            summary, frames = self._checked(db, run_id)
            item = next((f for f in frames if f["frame"] == frame), None)
            if item is None:
                raise KeyError(frame)
            identity = {"runId": run_id, "mode": summary["mode"], "objectSha256": item["objectSha256"]}
            binding = db.execute("SELECT manifest_sha FROM sensor_archives WHERE run_id=?", (run_id,)).fetchone()
            if binding is not None:
                expected = self.objects.fetch(summary["archiveSha256"])["recording"]["rawSensorArchive"]
                entries = verify_manifest(self.objects.fetch(binding[0]), expected, frames)
                samples = sorted((kind, row) for (kind, n), row in entries.items() if n == frame)
                indexed = db.execute("SELECT kind,object_sha FROM sensor_samples WHERE run_id=? AND frame=? ORDER BY kind",
                                     (run_id, frame)).fetchall()
                _require(indexed == [(kind, row["sha256"]) for kind, row in samples], "sensor index drift")
                identity["sensorSamples"] = []
                for kind, row in samples:
                    self.binary.verify(row["sha256"])
                    identity["sensorSamples"].append({"kind": kind, "timestamp": row["timestamp"],
                        "format": row["metadata"]["format"], "bytes": row["bytes"], "sha256": row["sha256"]})
            return identity, self.objects.fetch(item["objectSha256"])

    def ingest_sensors(self, run_id, reader):
        """Offline import of finalized packets only. No engine request or realtime-path I/O."""
        from modules.platform.modules.resource_library.api.ports import sensor_objects as _port_resource_library_sensor_objects
        prepare_import = _port_resource_library_sensor_objects.prepare_import
        with self._session() as db:
            summary, frames = self._checked(db, run_id)
        archive = self.objects.fetch(summary["archiveSha256"])
        expected = (archive.get("recording") or {}).get("rawSensorArchive")
        _require(summary["mode"] == "single-ai" and expected, "no bound raw sensor receipt")
        document, rows = prepare_import(reader, expected, frames, self.binary)
        manifest = self.objects.put(document)
        with self._session(write=True) as db:
            binding = db.execute("SELECT archive_sha FROM runs WHERE run_id=?", (run_id,)).fetchone()
            _require(binding == (summary["archiveSha256"],), "Run changed during sensor import")
            existing = db.execute("SELECT manifest_sha FROM sensor_archives WHERE run_id=?", (run_id,)).fetchone()
            if existing is None:
                db.execute("INSERT INTO sensor_archives VALUES(?,?)", (run_id, manifest))
                db.executemany("INSERT INTO sensor_samples VALUES(?,?,?,?)",
                               [(run_id, kind, frame, sha) for kind, frame, sha in rows])
            else:
                _require(existing == (manifest,), "Run already has a different sensor archive")
            indexed = db.execute("SELECT kind,frame,object_sha FROM sensor_samples WHERE run_id=? ORDER BY kind,frame",
                                 (run_id,)).fetchall()
            _require(indexed == sorted(rows), "sensor index drift")
        return {"runId": run_id, "sampleCount": len(rows), "manifestSha256": manifest,
                "status": expected["status"], "productionAccepted": False}

    def sensor_sample(self, run_id, kind, frame):
        """Verify manifest, native clock, relational identity and original binary digest on read."""
        from modules.platform.modules.resource_library.api.ports import sensor_objects as _port_resource_library_sensor_objects
        verify_manifest = _port_resource_library_sensor_objects.verify_manifest
        _require(kind in ("camera", "lidar", "radar") and type(frame) is int and 0 <= frame < 2**53,
                 "invalid sensor lookup")
        with self._session() as db:
            summary, frames = self._checked(db, run_id)
            binding = db.execute("SELECT manifest_sha FROM sensor_archives WHERE run_id=?", (run_id,)).fetchone()
            if binding is None:
                raise KeyError(run_id)
            expected = self.objects.fetch(summary["archiveSha256"])["recording"]["rawSensorArchive"]
            entries = verify_manifest(self.objects.fetch(binding[0]), expected, frames)
            row = db.execute("SELECT object_sha FROM sensor_samples WHERE run_id=? AND kind=? AND frame=?",
                             (run_id, kind, frame)).fetchone()
            sample = entries.get((kind, frame))
            if sample is None and row is None:
                raise KeyError((kind, frame))
            _require(sample is not None and row == (sample["sha256"],), "sensor index drift")
        payload = self.binary.read_bytes(sample["sha256"])
        _require(len(payload) == sample["bytes"], "sensor object size differs from manifest")
        return sample, payload

    def archive(self, run_id):
        return self.objects.fetch(self.summary(run_id)["archiveSha256"])
