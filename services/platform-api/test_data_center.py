"""P18 data center tests — stdlib only (unittest + urllib).

Run from services/platform-api:
    ../../.venv/bin/python -m unittest test_data_center -v

Covered (P18 gate: catalog / lineage / archive / export / cleanup):
- Pure logic: catalog build (nine categories present, derived from real
  domain records, no data copied), filter + pagination (P15 lesson: the
  index query must page, never return the full list), lineage (present
  links + missing links marked, unknown run -> None), export generation
  (JSON/CSV/scenario/trajectory/metrics/logs/PDF all carry real data,
  missing items listed, never invented), minimal PDF (valid %PDF with a
  correct xref table), cleanup impact (only expired archives + expired/
  failed export jobs are targets; originals are never listed)
- Store: JsonFileDataCenterStore save/load/list/delete + payload files,
  corrupt files skipped in list and rejected on load
- HTTP + real uvicorn (127.0.0.1:8145, temp dirs for scenarios /
  management / replays / evaluations / data-center): overview counts,
  catalog pagination + filters + unknown category 400 + empty range 200,
  lineage 404 / real-run lineage, policies CRUD + validation, archive
  (terminal only, repeat 400, unknown 404), exports in all seven
  formats (download content checks), unknown format 400, unknown-run
  scope -> job ready with missing[], permissions (viewer export 403,
  viewer/operator cleanup 403, operator export 200), audit entries,
  cleanup dryRun / confirm / 409 while a Run is running / originals
  intact after cleanup
- HTTP + second uvicorn (127.0.0.1:8146, pre-seeded expired archive):
  cleanup actually deletes the expired archive manifest and nothing else

Port allocation (one uvicorn per file, no sharing): 8123 precision,
8124 scene_model, 8125 participants, 8126 environment, 8127 sensors_p11,
8128 scenario_persistence, 8130 run_control, 8134 realtime_monitoring,
8138 replay, 8141 management, 8143 evaluation, 8145 data-center (8146
is the second, pre-seeded server used by this same file).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app.main as main_module  # noqa: E402
from app.data_center import (  # noqa: E402
    build_archive_record, build_catalog, build_export, build_lineage,
    build_pdf_document, catalog_overview, cleanup_impact, filter_catalog,
    paginate, resolve_scope,
)
from app.data_center_store import JsonFileDataCenterStore  # noqa: E402

TEST_PORT = 8145
TEST_PORT_EXPIRED = 8146
BASE = f"http://127.0.0.1:{TEST_PORT}"
BASE_EXPIRED = f"http://127.0.0.1:{TEST_PORT_EXPIRED}"
SEED_SCENARIO = "8816be46-c978-52d7-9afa-9a48a9d7f58a"  # City Intersection Cruise


def http(method: str, path: str, body: dict | None = None,
         base: str = BASE, headers: dict | None = None):
    req = urllib.request.Request(
        base + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type") or ""
            if ctype.startswith("application/json"):
                return resp.status, json.loads(raw)
            return resp.status, raw
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, raw


def _ctx(*, run_id="run-1"):
    """Synthetic derivation context with one of everything."""
    scenario = {"id": "sc-1", "name": "City", "projectId": "proj-1",
                "createdAt": "2026-12-01T00:00:00+00:00",
                "versions": [{"id": "v1"}, {"id": "v2"}],
                "snapshot": {"egoVehicle": {"model": "ferrari_488"},
                             "sensors": [{"id": "lidar"}]}}
    return {
        "scenarios": {"sc-1": scenario},
        "projects": {"proj-1": {"id": "proj-1", "name": "P1"}},
        "test_tasks": {"task-1": {"id": "task-1", "projectId": "proj-1",
                                  "runIds": [run_id]}},
        "resources": {
            "veh-1": {"id": "veh-1", "type": "vehicle", "name": "Sedan",
                      "createdAt": "2026-12-01T00:00:00+00:00"},
            "sen-1": {"id": "sen-1", "type": "sensor", "name": "LiDAR",
                      "createdAt": "2026-12-01T00:00:00+00:00"},
        },
        "algorithms": {"alg-1": {"id": "alg-1", "name": "Planner"}},
        "run_history": [{
            "runId": run_id, "scenarioId": "sc-1",
            "startedAt": "2026-12-01T00:00:00+00:00",
            "endedAt": "2026-12-01T00:00:02+00:00",
            "frames": 40, "simulationTime": 2.0,
            "collisions": 0, "nearMisses": 0,
            "bsmCount": 5, "bsmVutCount": 5,
            "runRecordId": "rec-1", "runState": "COMPLETED"}],
        "live_run": None,
        "replays": [{
            "runId": run_id, "recordId": "rec-1", "scenarioId": "sc-1",
            "scenarioName": "City", "version": 2, "engine": "demo",
            "terminalState": "COMPLETED", "sampleRateHz": 20,
            "frameCount": 40, "durationSec": 2.0, "truncated": False,
            "gapCount": 0, "eventCount": 2,
            "createdAt": "2026-12-01T00:00:02+00:00"}],
        "evaluations": {"eval-1": {
            "id": "eval-1", "runId": run_id, "taskId": "task-1",
            "ruleVersion": "v1", "verdict": "passed",
            "metrics": [{"metricId": "safety.collisions", "name": "碰撞总数",
                         "value": 0, "unit": "次", "threshold": 0,
                         "rule": "eq", "result": "passed",
                         "dataStatus": "complete", "detail": ""}],
            "completeness": {"frames": {"status": "complete", "detail": ""}},
            "createdAt": "2026-12-01T00:00:03+00:00"}},
        "metric_latest": {"safety.collisions": {
            "id": "safety.collisions@v1", "metricId": "safety.collisions",
            "version": 1, "createdAt": "2026-12-01T00:00:00+00:00"}},
        "audit_logs": [{"id": "audit-1", "actorId": "admin",
                        "action": "data-center.export",
                        "entityType": "export-job", "entityId": "job-1",
                        "createdAt": "2026-12-01T00:00:04+00:00"}],
        "sizes": {"replays/run-1": 29744},
        "replay_loader": _replay_loader,
    }


def _replay_loader(rid):
    if rid != "run-1":
        raise FileNotFoundError(rid)
    return {
        "runId": rid, "snapshotHash": "abc123def456", "engine": "demo",
        "frames": [{"frameId": i + 1, "simTime": round((i + 1) * 0.05, 2),
                    "ego": {"x": 1.0 * i, "y": 0.0, "yaw": 0.0,
                            "speed": 2.0, "accel": 0.1},
                    "npcs": []} for i in range(40)],
        "events": [{"seq": 1, "time": 1.0, "type": "info",
                    "message": "start"},
                   {"seq": 2, "time": 2.0, "type": "info",
                    "message": "end"}]}


class TestCatalog(unittest.TestCase):
    def test_nine_categories_present(self):
        entries = build_catalog(_ctx())
        cats = {e["category"] for e in entries}
        self.assertEqual(
            cats, {"Scene", "Vehicle", "Control", "Trajectory", "Sensor",
                   "Event", "Log", "Metric", "Report"})
        # Derived, not copied: Trajectory points at the replay file.
        traj = [e for e in entries if e["category"] == "Trajectory"][0]
        self.assertEqual(traj["source"], "replays/run-1")
        self.assertEqual(traj["count"], 40)
        self.assertEqual(traj["size"], 29744)
        self.assertEqual(traj["runId"], "run-1")
        self.assertEqual(traj["taskId"], "task-1")
        self.assertEqual(traj["projectId"], "proj-1")

    def test_truncated_replay_is_partial(self):
        ctx = _ctx()
        ctx["replays"][0]["truncated"] = True
        entries = build_catalog(ctx)
        traj = [e for e in entries if e["category"] == "Trajectory"][0]
        self.assertEqual(traj["completeness"], "partial")

    def test_filter_and_paginate(self):
        entries = build_catalog(_ctx())
        self.assertEqual(len(filter_catalog(entries, category="Scene")), 1)
        self.assertEqual(len(filter_catalog(entries, run_id="run-1")), 5)
        self.assertEqual(
            len(filter_catalog(entries, from_iso="2026-12-02T00:00:00+00:00")),
            0)
        page, total = paginate(entries, 2, 0)
        self.assertEqual(len(page), 2)
        self.assertEqual(total, len(entries))
        page2, _ = paginate(entries, 2, 2)
        self.assertNotEqual(page[0]["id"], page2[0]["id"])
        # limit is clamped to 200.
        _, total2 = paginate(entries, 5000, 0)
        self.assertEqual(total2, len(entries))

    def test_overview_counts(self):
        view = catalog_overview(build_catalog(_ctx()))
        self.assertEqual(view["counts"]["Scene"], 1)
        self.assertEqual(view["counts"]["Trajectory"], 1)
        self.assertEqual(view["counts"]["Report"], 1)
        self.assertEqual(view["total"], len(build_catalog(_ctx())))
        self.assertGreater(view["totalSize"], 0)


class TestLineage(unittest.TestCase):
    def test_full_chain_present(self):
        chain = build_lineage("run-1", _ctx())
        self.assertIsNotNone(chain)
        by_key = {l["key"]: l for l in chain["links"]}
        self.assertEqual(by_key["project"]["status"], "present")
        self.assertEqual(by_key["task"]["status"], "present")
        self.assertEqual(by_key["run"]["status"], "present")
        self.assertIn("快照", by_key["scenarioSnapshot"]["detail"])
        self.assertEqual(by_key["metrics"]["status"], "present")
        self.assertEqual(by_key["evaluation"]["status"], "present")
        self.assertEqual(by_key["report"]["status"], "present")
        self.assertEqual(chain["missingCount"], 1)  # 仅算法未绑定

    def test_missing_links_marked_not_invented(self):
        ctx = _ctx()
        ctx["evaluations"] = {}
        ctx["replays"] = []
        ctx["test_tasks"] = {}
        ctx["replay_loader"] = lambda rid: (_ for _ in ()).throw(
            FileNotFoundError(rid))
        chain = build_lineage("run-1", ctx)
        by_key = {l["key"]: l for l in chain["links"]}
        self.assertEqual(by_key["task"]["status"], "missing")
        self.assertEqual(by_key["project"]["status"], "missing")
        self.assertEqual(by_key["events"]["status"], "missing")
        self.assertEqual(by_key["metrics"]["status"], "missing")
        self.assertEqual(by_key["report"]["status"], "missing")
        # Run itself is still known from history.
        self.assertEqual(by_key["run"]["status"], "present")

    def test_unknown_run_is_none(self):
        self.assertIsNone(build_lineage("no-such-run", _ctx()))


class TestExport(unittest.TestCase):
    def test_json_bundle_carries_real_data(self):
        name, media, content, missing, count = build_export(
            {"runId": "run-1"}, "json", _ctx(), "trace-1")
        self.assertEqual(media, "application/json")
        bundle = json.loads(content)
        self.assertEqual(bundle["traceId"], "trace-1")
        self.assertEqual(count, 1)
        self.assertEqual(bundle["runs"][0]["runId"], "run-1")
        self.assertEqual(bundle["runs"][0]["evaluations"][0]["verdict"],
                         "passed")
        self.assertEqual(missing, [])

    def test_unknown_run_scope_is_missing_not_invented(self):
        _, _, content, missing, count = build_export(
            {"runId": "nope"}, "json", _ctx(), "trace-2")
        self.assertEqual(count, 0)
        self.assertTrue(any("nope" in m for m in missing))
        bundle = json.loads(content)
        self.assertEqual(bundle["runs"], [])
        self.assertTrue(bundle["missing"])

    def test_trajectory_csv_rows(self):
        name, media, content, missing, count = build_export(
            {"runId": "run-1"}, "trajectory", _ctx(), "trace-3")
        self.assertEqual(name, "trajectory.csv")
        lines = content.decode("utf-8").strip().split("\n")
        self.assertEqual(len(lines), 41)  # header + 40 frames
        self.assertTrue(lines[0].startswith("runId,frameId,simTime"))
        self.assertEqual(count, 40)
        self.assertEqual(missing, [])

    def test_trajectory_without_replay_is_missing(self):
        ctx = _ctx()
        ctx["replay_loader"] = lambda rid: (_ for _ in ()).throw(
            FileNotFoundError(rid))
        _, _, content, missing, count = build_export(
            {"runId": "run-1"}, "trajectory", ctx, "trace-4")
        self.assertEqual(count, 0)
        self.assertTrue(any("无回放归档" in m for m in missing))

    def test_metrics_csv_and_logs(self):
        _, _, content, missing, count = build_export(
            {"runId": "run-1"}, "metrics", _ctx(), "trace-5")
        rows = content.decode("utf-8").strip().split("\n")
        self.assertEqual(len(rows), 2)
        self.assertIn("safety.collisions", rows[1])
        self.assertIn("passed", rows[1])
        self.assertEqual(count, 1)
        _, _, content, missing, count = build_export(
            {"runId": "run-1"}, "logs", _ctx(), "trace-6")
        bundle = json.loads(content)
        self.assertEqual(len(bundle["events"]), 2)
        self.assertEqual(bundle["events"][0]["runId"], "run-1")
        self.assertEqual(count, 2)  # 2 events + 0 audit logs in scope

    def test_scenario_export(self):
        _, _, content, missing, count = build_export(
            {"runId": "run-1"}, "scenario", _ctx(), "trace-7")
        bundle = json.loads(content)
        self.assertEqual(count, 1)
        self.assertEqual(bundle["scenarios"][0]["scenario"]["id"], "sc-1")

    def test_row_cap_truncates_and_notes(self):
        ctx = _ctx()
        big = _replay_loader("run-1")
        big["frames"] = big["frames"] * 300  # 12000 frames
        ctx["replay_loader"] = lambda rid: big
        import app.data_center as dc
        old = dc.EXPORT_MAX_ROWS
        dc.EXPORT_MAX_ROWS = 100
        try:
            _, _, _, missing, count = build_export(
                {"runId": "run-1"}, "trajectory", ctx, "trace-8")
        finally:
            dc.EXPORT_MAX_ROWS = old
        self.assertEqual(count, 100)
        self.assertTrue(any("超上限" in m for m in missing))

    def test_unsupported_format(self):
        with self.assertRaises(ValueError):
            build_export({"runId": "run-1"}, "xml", _ctx(), "trace-9")


class TestPdf(unittest.TestCase):
    def test_minimal_pdf_is_valid(self):
        data = build_pdf_document(
            "AW-HIL Evaluation Report",
            [("Evaluation eval-1", ["Run: run-1", "Verdict: passed"])],
            "2026-12-01T00:00:00+00:00")
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertIn(b"Verdict: passed", data)
        self.assertIn(b"startxref", data)
        # xref offsets must point at the right object headers.
        xref_at = data.index(b"xref\n")
        trailer_at = data.index(b"trailer\n", xref_at)
        entries = data[xref_at:trailer_at].decode("ascii").splitlines()
        self.assertEqual(entries[0], "xref")
        n = int(entries[1].split()[1])
        offsets = [int(e.split()[0]) for e in entries[3:3 + n - 1]]
        self.assertEqual(len(offsets), n - 1)
        for i, off in enumerate(offsets, start=1):
            self.assertTrue(data[off:].startswith(f"{i} 0 obj".encode()),
                            f"object {i} offset wrong")

    def test_pdf_escapes_non_ascii(self):
        data = build_pdf_document("T", [("H", ["中文 metric", "a(b)c"])],
                                  "2026-12-01T00:00:00+00:00")
        self.assertNotIn("中文".encode("utf-8"), data)
        self.assertIn(b"a\\(b\\)c", data)


class TestArchiveAndCleanup(unittest.TestCase):
    def test_archive_record_is_manifest_not_copy(self):
        rec = build_archive_record("run-1", {"id": "pol-1",
                                             "retentionDays": 90},
                                   _ctx(), "2026-12-01T00:00:00+00:00")
        self.assertEqual(rec["runId"], "run-1")
        self.assertEqual(rec["retentionDays"], 90)
        self.assertEqual(rec["retainUntil"], "2027-03-01T00:00:00+00:00")
        cats = {i["category"] for i in rec["items"]}
        self.assertIn("Trajectory", cats)
        self.assertIn("Report", cats)
        # No frame payload is copied into the manifest.
        self.assertNotIn("frames", json.dumps(rec))

    def test_cleanup_impact_only_expired(self):
        archives = [
            {"id": "a-old", "retainUntil": "2020-01-01T00:00:00+00:00"},
            {"id": "a-new", "retainUntil": "2999-01-01T00:00:00+00:00"},
        ]
        jobs = [
            {"id": "j-failed", "status": "failed", "fileSize": 10,
             "createdAt": "2026-12-01T00:00:00+00:00"},
            {"id": "j-fresh", "status": "ready", "fileSize": 20,
             "createdAt": "2026-12-01T00:00:00+00:00"},
            {"id": "j-old", "status": "ready", "fileSize": 30,
             "createdAt": "2020-01-01T00:00:00+00:00"},
        ]
        impact = cleanup_impact(archives, jobs, "2026-12-01T00:00:00+00:00",
                                {"a-old": 123})
        self.assertEqual(impact["archives"]["count"], 1)
        self.assertEqual(impact["archives"]["ids"], ["a-old"])
        self.assertEqual(impact["archives"]["bytes"], 123)
        self.assertEqual(impact["exportJobs"]["count"], 2)
        self.assertEqual(impact["exportJobs"]["bytes"], 40)
        self.assertEqual(impact["totalCount"], 3)


class TestDataCenterStore(unittest.TestCase):
    def test_save_load_list_delete_and_payload(self):
        with tempfile.TemporaryDirectory() as d:
            store = JsonFileDataCenterStore(d)
            store.save("archive-policies",
                       {"id": "p1", "retentionDays": 90})
            self.assertEqual(store.load("archive-policies", "p1")["retentionDays"], 90)
            store.save_payload("job-1", b"hello")
            self.assertEqual(store.load_payload("job-1"), b"hello")
            self.assertEqual(len(store.list("archive-policies")), 1)
            self.assertTrue(store.delete_payload("job-1"))
            self.assertTrue(store.delete("archive-policies", "p1"))
            self.assertEqual(store.list("archive-policies"), [])
            with self.assertRaises(FileNotFoundError):
                store.load_payload("job-1")

    def test_corrupt_file_skipped_in_list_rejected_on_load(self):
        with tempfile.TemporaryDirectory() as d:
            store = JsonFileDataCenterStore(d)
            store.save("archives", {"id": "a1", "runId": "r1"})
            bad = os.path.join(d, "archives", "a2.json")
            with open(bad, "w", encoding="utf-8") as fh:
                fh.write("{not json")
            self.assertEqual([r["id"] for r in store.list("archives")], ["a1"])
            with self.assertRaises(ValueError):
                store.load("archives", "a2")


def run_to_completed(duration_sec=2, base=BASE):
    """Start a real Demo run and wait for COMPLETED; return its runId."""
    code, run = http("POST", "/api/v1/engine/run",
                     {"scenarioId": SEED_SCENARIO,
                      "durationSec": duration_sec}, base=base)
    assert code == 200, run
    code, started = http("POST", "/api/v1/engine/run/start", {}, base=base)
    assert code == 200, started
    deadline = time.time() + 20
    while time.time() < deadline:
        code, status = http("GET", "/api/v1/engine/status", base=base)
        rec = (status["data"] or {}).get("runRecord") or {}
        if rec.get("state") == "COMPLETED":
            return rec["runId"]
        time.sleep(0.5)
    raise AssertionError(f"run did not COMPLETE: {status}")


class TestHttpDataCenter(unittest.TestCase):
    scen_dir = mgmt_dir = replay_dir = eval_dir = dc_dir = proc = None
    project_id = run_id = None

    @classmethod
    def setUpClass(cls):
        cls.scen_dir = tempfile.TemporaryDirectory()
        cls.mgmt_dir = tempfile.TemporaryDirectory()
        cls.replay_dir = tempfile.TemporaryDirectory()
        cls.eval_dir = tempfile.TemporaryDirectory()
        cls.dc_dir = tempfile.TemporaryDirectory()
        env = dict(os.environ,
                   AW_HIL_SCENARIO_DIR=cls.scen_dir.name,
                   AW_HIL_MANAGEMENT_DIR=cls.mgmt_dir.name,
                   AW_HIL_REPLAY_DIR=cls.replay_dir.name,
                   AW_HIL_EVALUATION_DIR=cls.eval_dir.name,
                   AW_HIL_DATA_CENTER_DIR=cls.dc_dir.name)
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--port", str(TEST_PORT), "--host", "127.0.0.1"],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                code, _ = http("GET", "/health")
                if code == 200:
                    break
            except OSError:
                pass
            time.sleep(0.3)
        else:
            raise RuntimeError("test server did not start")
        code, proj = http("POST", "/api/v1/projects",
                          {"code": "proj-dc", "name": "DC Project"})
        assert code == 200, proj
        cls.project_id = proj["data"]["id"]
        cls.run_id = run_to_completed(duration_sec=2)
        # Wait for the auto-evaluation (P17) of that run.
        deadline = time.time() + 20
        while time.time() < deadline:
            code, evs = http("GET", f"/api/v1/evaluations?runId={cls.run_id}")
            if code == 200 and (evs["data"].get("evaluations") or []):
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("auto-evaluation did not appear")

    @classmethod
    def tearDownClass(cls):
        if cls.proc is not None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
        for d in (cls.scen_dir, cls.mgmt_dir, cls.replay_dir, cls.eval_dir,
                  cls.dc_dir):
            if d is not None:
                d.cleanup()

    def _run_to_completed(self, duration_sec=2):
        return run_to_completed(duration_sec=duration_sec)

    def _export(self, fmt, scope):
        code, job = http("POST", "/api/v1/data-center/exports",
                         {"scope": scope, "format": fmt})
        self.assertEqual(code, 200, job)
        job = job["data"]
        self.assertEqual(job["status"], "ready", job)
        code, body = http("GET", f"/api/v1/data-center/exports/{job['id']}")
        self.assertEqual(code, 200, body)
        return job, body

    # -- overview / catalog ------------------------------------------------
    def test_overview_counts(self):
        code, view = http("GET", "/api/v1/data-center/overview")
        self.assertEqual(code, 200, view)
        counts = view["data"]["counts"]
        self.assertGreaterEqual(counts["Scene"], 3)
        self.assertGreaterEqual(counts["Trajectory"], 1)
        self.assertGreaterEqual(counts["Report"], 1)
        self.assertEqual(counts["Metric"], 29)
        self.assertGreater(view["data"]["total"], 0)

    def test_catalog_pagination_and_filters(self):
        code, page = http("GET", "/api/v1/data-center/catalog?limit=2&offset=0")
        self.assertEqual(code, 200, page)
        self.assertEqual(len(page["data"]["entries"]), 2)
        total = page["data"]["total"]
        self.assertGreater(total, 2)
        code, page2 = http("GET", "/api/v1/data-center/catalog?limit=2&offset=2")
        self.assertNotEqual(page["data"]["entries"][0]["id"],
                            page2["data"]["entries"][0]["id"])
        code, traj = http("GET",
                          "/api/v1/data-center/catalog?category=Trajectory")
        self.assertEqual(code, 200, traj)
        self.assertTrue(all(e["category"] == "Trajectory"
                            for e in traj["data"]["entries"]))
        self.assertGreaterEqual(traj["data"]["total"], 1)
        code, run = http("GET",
                         f"/api/v1/data-center/catalog?runId={self.run_id}")
        self.assertGreaterEqual(run["data"]["total"], 1)
        code, bad = http("GET", "/api/v1/data-center/catalog?category=Nope")
        self.assertEqual(code, 400, bad)
        code, empty = http("GET",
                           "/api/v1/data-center/catalog?from=2999-01-01T00:00:00Z")
        self.assertEqual(code, 200, empty)
        self.assertEqual(empty["data"]["entries"], [])

    # -- lineage -----------------------------------------------------------
    def test_lineage_unknown_404(self):
        code, body = http("GET", "/api/v1/data-center/lineage/no-such-run")
        self.assertEqual(code, 404, body)

    def test_lineage_real_run(self):
        code, chain = http("GET", f"/api/v1/data-center/lineage/{self.run_id}")
        self.assertEqual(code, 200, chain)
        by_key = {l["key"]: l for l in chain["data"]["links"]}
        self.assertEqual(by_key["run"]["status"], "present")
        self.assertEqual(by_key["scenarioSnapshot"]["status"], "present")
        self.assertEqual(by_key["metrics"]["status"], "present")
        self.assertEqual(by_key["evaluation"]["status"], "present")
        self.assertEqual(by_key["report"]["status"], "present")
        # The direct engine run has no owning task.
        self.assertEqual(by_key["task"]["status"], "missing")

    # -- policies / archive ------------------------------------------------
    def test_policies_crud_and_validation(self):
        code, pol = http("POST", "/api/v1/data-center/archive-policies",
                         {"scope": {"type": "all"}, "retentionDays": 30})
        self.assertEqual(code, 200, pol)
        self.assertEqual(pol["data"]["retentionDays"], 30)
        pid = pol["data"]["id"]
        code, bad = http("POST", "/api/v1/data-center/archive-policies",
                         {"retentionDays": 0})
        self.assertEqual(code, 400, bad)
        code, bad = http("POST", "/api/v1/data-center/archive-policies",
                         {"scope": {"type": "project"}})
        self.assertEqual(code, 400, bad)
        code, lst = http("GET", "/api/v1/data-center/archive-policies")
        self.assertTrue(any(p["id"] == pid for p in lst["data"]["archivePolicies"]))
        code, gone = http("DELETE",
                          "/api/v1/data-center/archive-policies/nope")
        self.assertEqual(code, 404, gone)
        code, deleted = http("DELETE", f"/api/v1/data-center/archive-policies/{pid}")
        self.assertEqual(code, 200, deleted)

    def test_archive_terminal_only_and_repeat_400(self):
        code, arch = http("POST", "/api/v1/data-center/archive",
                          {"runId": self.run_id})
        self.assertEqual(code, 200, arch)
        cats = {i["category"] for i in arch["data"]["items"]}
        self.assertIn("Trajectory", cats)
        self.assertIn("Report", cats)
        self.assertEqual(arch["data"]["retentionDays"], 90)
        code, again = http("POST", "/api/v1/data-center/archive",
                           {"runId": self.run_id})
        self.assertEqual(code, 400, again)
        code, unknown = http("POST", "/api/v1/data-center/archive",
                             {"runId": "no-such-run"})
        self.assertEqual(code, 404, unknown)
        code, lst = http("GET", "/api/v1/data-center/archives")
        self.assertTrue(any(a["runId"] == self.run_id
                            for a in lst["data"]["archives"]))

    # -- exports -----------------------------------------------------------
    def test_export_json(self):
        job, body = self._export("json", {"runId": self.run_id})
        self.assertEqual(job["recordCount"], 1)
        self.assertEqual(body["runs"][0]["runId"], self.run_id)
        self.assertEqual(body["runs"][0]["evaluations"][0]["verdict"], "passed")

    def test_export_csv(self):
        job, body = self._export("csv", {"runId": self.run_id})
        text = body.decode("utf-8")
        self.assertTrue(text.startswith("id,category,projectId"))
        self.assertIn("Trajectory", text)
        self.assertGreater(job["recordCount"], 0)

    def test_export_scenario(self):
        job, body = self._export("scenario", {"runId": self.run_id})
        self.assertEqual(body["scenarios"][0]["scenario"]["id"], SEED_SCENARIO)
        self.assertEqual(job["recordCount"], 1)

    def test_export_trajectory(self):
        job, body = self._export("trajectory", {"runId": self.run_id})
        lines = body.decode("utf-8").strip().split("\n")
        self.assertEqual(len(lines), 41)  # header + 40 frames (2 s x 20 Hz)
        self.assertTrue(lines[0].startswith("runId,frameId,simTime"))
        self.assertEqual(job["recordCount"], 40)

    def test_export_metrics(self):
        job, body = self._export("metrics", {"runId": self.run_id})
        text = body.decode("utf-8")
        self.assertIn("safety.collisions", text)
        self.assertIn("v1", text)
        self.assertEqual(job["recordCount"], 29)

    def test_export_logs(self):
        job, body = self._export("logs", {"runId": self.run_id})
        self.assertIn("events", body)
        self.assertIn("auditLogs", body)

    def test_export_pdf(self):
        job, body = self._export("pdf", {"runId": self.run_id})
        self.assertIsInstance(body, bytes)
        self.assertTrue(body.startswith(b"%PDF-1.4"))
        self.assertIn(b"Verdict: passed", body)
        self.assertIn(b"safety.collisions", body)

    def test_export_unknown_format_400(self):
        code, body = http("POST", "/api/v1/data-center/exports",
                          {"scope": {}, "format": "xml"})
        self.assertEqual(code, 400, body)

    def test_export_unknown_run_scope_is_missing(self):
        code, job = http("POST", "/api/v1/data-center/exports",
                         {"scope": {"runId": "no-such-run"},
                          "format": "trajectory"})
        self.assertEqual(code, 200, job)
        job = job["data"]
        self.assertEqual(job["status"], "ready")
        self.assertEqual(job["recordCount"], 0)
        self.assertTrue(job["missing"])

    # -- permissions / audit ----------------------------------------------
    def test_export_permissions(self):
        code, user = http("POST", "/api/v1/users",
                          {"name": "Viewer", "role": "viewer"})
        self.assertEqual(code, 200, user)
        viewer = user["data"]["id"]
        code, body = http("POST", "/api/v1/data-center/exports",
                          {"scope": {"runId": self.run_id}, "format": "json"},
                          headers={"X-AW-User": viewer})
        self.assertEqual(code, 403, body)
        code, user2 = http("POST", "/api/v1/users",
                           {"name": "Operator", "role": "operator"})
        self.assertEqual(code, 200, user2)
        operator = user2["data"]["id"]
        code, job = http("POST", "/api/v1/data-center/exports",
                         {"scope": {"runId": self.run_id}, "format": "json"},
                         headers={"X-AW-User": operator})
        self.assertEqual(code, 200, job)
        code, body = http("POST", "/api/v1/data-center/cleanup",
                          {"confirm": True},
                          headers={"X-AW-User": operator})
        self.assertEqual(code, 403, body)
        code, body = http("POST", "/api/v1/data-center/cleanup",
                          {"confirm": True},
                          headers={"X-AW-User": viewer})
        self.assertEqual(code, 403, body)

    def test_export_writes_audit(self):
        code, logs = http("GET",
                          "/api/v1/audit-logs?entityType=export-job&limit=5")
        self.assertEqual(code, 200, logs)
        self.assertTrue(any(e.get("action") == "data-center.export"
                            for e in logs["data"]["auditLogs"]))

    # -- cleanup -----------------------------------------------------------
    def test_cleanup_dry_run_then_noop_confirm(self):
        code, dry = http("POST", "/api/v1/data-center/cleanup", {})
        self.assertEqual(code, 200, dry)
        self.assertTrue(dry["data"]["dryRun"])
        self.assertFalse(dry["data"]["executed"])
        self.assertIn("archives", dry["data"])
        self.assertIn("exportJobs", dry["data"])
        code, done = http("POST", "/api/v1/data-center/cleanup",
                          {"confirm": True})
        self.assertEqual(code, 200, done)
        self.assertTrue(done["data"]["executed"])
        # Originals survive cleanup: scenarios, replays, evaluations intact.
        code, scs = http("GET", "/api/v1/scenarios")
        self.assertGreaterEqual(len(scs["data"]["scenarios"]), 3)
        code, reps = http("GET", "/api/v1/replays")
        self.assertTrue(any(r["runId"] == self.run_id
                            for r in reps["data"]["replays"]))
        code, evs = http("GET", f"/api/v1/evaluations?runId={self.run_id}")
        self.assertTrue(evs["data"]["evaluations"])

    def test_cleanup_blocked_while_running(self):
        code, run = http("POST", "/api/v1/engine/run",
                         {"scenarioId": SEED_SCENARIO, "durationSec": 30})
        self.assertEqual(code, 200, run)
        code, started = http("POST", "/api/v1/engine/run/start", {})
        self.assertEqual(code, 200, started)
        try:
            code, body = http("POST", "/api/v1/data-center/cleanup",
                              {"confirm": True})
            self.assertEqual(code, 409, body)
        finally:
            code, stopped = http("POST", "/api/v1/engine/run/stop", {})
            self.assertEqual(code, 200, stopped)


class TestHttpCleanupExpired(unittest.TestCase):
    """Pre-seeded expired archive: cleanup must delete it and nothing else."""

    dc_dir = proc = None
    _dirs = ()

    @classmethod
    def setUpClass(cls):
        cls.dc_dir = tempfile.TemporaryDirectory()
        os.makedirs(os.path.join(cls.dc_dir.name, "archives"), exist_ok=True)
        archive = {
            "format": "aw-hil-data-center-file", "formatVersion": 1,
            "kind": "archives",
            "record": {
                "id": "arch-old", "runId": "run-old",
                "policyId": None, "taskId": None, "scenarioId": SEED_SCENARIO,
                "archivedAt": "2020-01-01T00:00:00+00:00",
                "retainUntil": "2020-04-01T00:00:00+00:00",
                "retentionDays": 90, "items": [], "status": "archived",
                "createdBy": "admin",
            },
        }
        with open(os.path.join(cls.dc_dir.name, "archives", "arch-old.json"),
                  "w", encoding="utf-8") as fh:
            json.dump(archive, fh)
        # All stores on temp dirs: this server must never touch the repo's
        # real data (cleanup deletes files — it must only ever see temp data).
        cls._dirs = tuple(tempfile.TemporaryDirectory() for _ in range(4))
        scen_dir, mgmt_dir, replay_dir, eval_dir = cls._dirs
        env = dict(os.environ,
                   AW_HIL_SCENARIO_DIR=scen_dir.name,
                   AW_HIL_MANAGEMENT_DIR=mgmt_dir.name,
                   AW_HIL_REPLAY_DIR=replay_dir.name,
                   AW_HIL_EVALUATION_DIR=eval_dir.name,
                   AW_HIL_DATA_CENTER_DIR=cls.dc_dir.name)
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app",
             "--port", str(TEST_PORT_EXPIRED), "--host", "127.0.0.1"],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                code, _ = http("GET", "/health", base=BASE_EXPIRED)
                if code == 200:
                    break
            except OSError:
                pass
            time.sleep(0.3)
        else:
            raise RuntimeError("test server did not start")

    @classmethod
    def tearDownClass(cls):
        if cls.proc is not None:
            cls.proc.terminate()
            try:
                cls.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
        if cls.dc_dir is not None:
            cls.dc_dir.cleanup()
        for d in cls._dirs:
            d.cleanup()

    def test_expired_archive_is_deleted_and_originals_survive(self):
        code, dry = http("POST", "/api/v1/data-center/cleanup", {},
                         base=BASE_EXPIRED)
        self.assertEqual(code, 200, dry)
        self.assertEqual(dry["data"]["archives"]["count"], 1)
        self.assertEqual(dry["data"]["archives"]["ids"], ["arch-old"])
        code, done = http("POST", "/api/v1/data-center/cleanup",
                          {"confirm": True}, base=BASE_EXPIRED)
        self.assertEqual(code, 200, done)
        self.assertEqual(done["data"]["deletedArchives"], 1)
        code, lst = http("GET", "/api/v1/data-center/archives",
                         base=BASE_EXPIRED)
        self.assertEqual(lst["data"]["archives"], [])
        # Seed scenarios (originals) are untouched by cleanup.
        code, scs = http("GET", "/api/v1/scenarios", base=BASE_EXPIRED)
        self.assertEqual(code, 200, scs)
        self.assertGreaterEqual(len(scs["data"]["scenarios"]), 3)


if __name__ == "__main__":
    unittest.main()
