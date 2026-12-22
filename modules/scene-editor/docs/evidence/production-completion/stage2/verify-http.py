"""Real isolated platform HTTP -> editor -> authority export verification.

Only program-generated protocol fixtures are used. No production identity,
production data paths, CARLA calls, physics claims, or modeling evidence.
"""
from pathlib import Path
import hashlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[6]
EVIDENCE = Path(__file__).resolve().parent

if len(sys.argv) > 1 and sys.argv[1] == "--platform":
    work, ready = Path(sys.argv[2]), Path(sys.argv[3])
    for key, folder in (("AW_HIL_MANAGEMENT_DIR", "management"), ("AW_HIL_SCENARIO_DIR", "scenarios"),
                        ("AW_HIL_REPLAY_DIR", "replays"), ("AW_HIL_EVALUATION_DIR", "evaluation"),
                        ("AW_HIL_DATA_CENTER_DIR", "data"), ("AW_HIL_ACTOR_ASSET_DIR", "assets")):
        os.environ[key] = str(work / folder)
    os.environ["AW_HIL_CARLA_GATEWAY_URL"] = "http://127.0.0.1:1"
    sys.path.insert(0, str(ROOT / "services/platform-api"))
    from app.main import app
    import uvicorn
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    ready.write_text(str(sock.getsockname()[1]))
    uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, workers=1)).run(sockets=[sock])
    sys.exit()

import httpx
from fastapi.testclient import TestClient

def check(condition, message):
    if not condition:
        raise AssertionError(message)

with tempfile.TemporaryDirectory(prefix="aw-authority-http-") as temp:
    work = Path(temp).resolve()
    ready = work / "ready.txt"
    bundled = Path("C:/Users/abc/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe")
    python = bundled if bundled.is_file() else Path(sys.executable)
    result = {"scope": "isolated real HTTP platform and editor API", "productionAccepted": False,
              "engineVerified": False, "testIdentityOnly": True, "checks": []}
    with (EVIDENCE / "http-platform.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen([str(python), "-B", __file__, "--platform", str(work), str(ready)],
                                   stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            end = time.monotonic() + 40
            while not ready.is_file():
                check(process.poll() is None and time.monotonic() < end, "isolated platform startup failed")
                time.sleep(.05)
            origin = "http://127.0.0.1:" + ready.read_text()
            with httpx.Client(base_url=origin, timeout=15, trust_env=False) as platform:
                while True:
                    try:
                        if platform.get("/api/v1/scenarios").status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    check(process.poll() is None and time.monotonic() < end, "isolated platform health failed")
                    time.sleep(.05)
                sys.path.insert(0, str(ROOT / "modules/scene-editor/api"))
                from test_asset_routes import RAW
                from test_documents import asset, example
                from test_road_routes import XML
                from app.schemas import SceneDocument
                from app.documents import to_snapshot, canonical_sha256
                os.environ["PLATFORM_API_URL"] = origin
                from app.main import app as editor
                auth = {"X-AW-User": "admin"}  # isolated fixture platform only
                source_sha = hashlib.sha256(RAW).hexdigest()
                response = platform.post("/api/v1/resources/actor-assets/files", content=RAW,
                                         headers={**auth, "X-Asset-Sha256": source_sha, "Content-Type": "model/gltf-binary"})
                check(response.status_code == 200, response.text)
                fixture = asset()
                fixture.update(assetId="authority-http-fixture", openScenario={
                    "source": "仅协议验证的工程测试设计，非车型参数",
                    "performance": {"maxSpeedMps": 10, "maxAccelerationMps2": 2, "maxDecelerationMps2": 3},
                    "frontAxle": {"maxSteering": .5, "wheelDiameter": .5, "trackWidth": 1.5, "positionX": 1.4, "positionZ": .25},
                    "rearAxle": {"maxSteering": 0, "wheelDiameter": .5, "trackWidth": 1.5, "positionX": -1.4, "positionZ": .25}})
                fixture["source"]["sha256"] = source_sha
                basis = {"forward": [1, 0, 0], "left": [0, 1, 0], "up": [0, 0, 1], "origin": [0, 0, 0]}
                frame = {"schemaVersion": "aw-hil.actor-frame/1", "glbSha256": source_sha, "unit": "m",
                         "handedness": "right", "glb": basis, "collision": basis, "engineVerified": False,
                         "source": {"method": "manual-review", "reference": "本脚本生成三角形的协议测试坐标，非真实车辆"}}
                response = platform.post("/api/v1/resources/actor-assets", json={"asset": fixture, "frameDeclaration": frame}, headers=auth)
                check(response.status_code == 200, response.text)
                document = example()
                xodr = XML.encode("utf-8")
                road_sha = hashlib.sha256(xodr).hexdigest()
                response = platform.post("/api/v1/scenarios/source-files", params={"name": "protocol-fixture.xodr"},
                                         content=xodr, headers={**auth, "Content-Type": "application/xml"})
                check(response.status_code == 200, response.text)
                document["road"] = {"source": "opendrive", "fileSha256": road_sha, "sourceFileId": road_sha, "roadMu": .8}
                document["actors"] = [document["actors"][0]]
                document["actors"][0]["assetId"] = fixture["assetId"]
                document["actors"][0]["behaviors"] = [{"action": "stop", "trigger": {"type": "time", "value": 10, "comparison": "at-least"}}]
                document["environment"] = {"weather": "clear", "clockTime": "12:00", "openScenario": {
                    "source": "协议测试工程设计，未校准", "dateTime": "2026-12-22T12:00:00", "cloudState": "free",
                    "sun": {"azimuthRad": 0, "elevationRad": .5, "intensity": 1000}, "fogVisualRangeM": 1000,
                    "roadFrictionScaleFactor": 1}}
                snapshot = to_snapshot(SceneDocument.model_validate(document))
                response = platform.post("/api/v1/scenarios", json={"snapshot": snapshot}, headers=auth)
                check(response.status_code == 200, response.text)
                row = response.json()["data"]
                sid, vid = row["id"], row["currentVersionId"]
                with TestClient(editor) as client:
                    reference = {"scenarioId": sid, "scenarioVersionId": vid}
                    response = client.post("/api/v1/scene-export/bundle", json=reference, headers=auth)
                    check(response.status_code == 200, response.text[:1200])
                    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                        manifest = json.loads(archive.read("manifest.json"))
                        xosc = archive.read("scene.xosc")
                    check(manifest["sourceSnapshotSha256"] == canonical_sha256(row["snapshot"]), "snapshot SHA mismatch")
                    check(b"SpeedAction" in xosc and b"AssignRouteAction" in xosc, "executable actions missing")
                    result["checks"].append({"name": "authority-version-asset-original-export", "passed": True,
                                             "scenarioId": sid, "scenarioVersionId": vid,
                                             "xoscSha256": hashlib.sha256(xosc).hexdigest(), "validation": manifest["validation"]})
                    admitted = client.post("/api/v1/scene-import/validate", content=response.content)
                    check(admitted.status_code == 200, admitted.text[:1200])
                    result["checks"].append({"name": "export-import-local-standard-closure", "passed": True,
                                             "engineVerified": admitted.json()["engineVerified"]})
                    old = platform.get(f"/api/v1/scenarios/{sid}/versions/{vid}").json()["data"]
                    changed = SceneDocument.model_validate(document)
                    changed.durationS = 80
                    response = platform.put(f"/api/v1/scenarios/{sid}", json={"snapshot": to_snapshot(changed, sid)},
                                            headers={**auth, "If-Match": '"' + row["snapshot"]["metadata"]["authoringDocument"]["sha256"] + '"'})
                    check(response.status_code == 200, response.text)
                    again = client.post("/api/v1/scene-export/bundle", json=reference, headers=auth)
                    check(again.status_code == 200, again.text[:1200])
                    with zipfile.ZipFile(io.BytesIO(again.content)) as archive:
                        repeated = json.loads(archive.read("manifest.json"))
                        for field in ("scenarioId", "scenarioVersionId", "documentSha256", "sourceSnapshotSha256", "sceneDocument", "assets"):
                            check(repeated[field] == manifest[field], "mutable draft changed immutable source: " + field)
                    result["checks"].append({"name": "draft-change-keeps-immutable-export", "passed": True})
                    job = client.post("/api/v1/scene-export/esmini", json=reference, headers=auth)
                    check(job.status_code == 202, job.text)
                    status_url, cancel_url = job.json()["statusUrl"], job.json()["cancelUrl"]
                    check(client.get(status_url, headers={"X-AW-User": "viewer"}).status_code == 404, "job ownership leaked")
                    timings = []
                    end = time.monotonic() + 20
                    while True:
                        started = time.perf_counter()
                        check(client.get("/health").status_code == 200, "health blocked")
                        check(client.get(f"/api/v1/scenarios/{sid}/versions/{vid}").status_code == 200, "scene read blocked")
                        timings.append((time.perf_counter() - started) * 1000)
                        current = client.get(status_url, headers=auth).json()
                        if current["status"] in ("SUCCEEDED", "FAILED", "TIMED_OUT", "CANCELLED"):
                            break
                        check(time.monotonic() < end, "job failed to complete within verification window")
                        time.sleep(.02)
                    check(current["status"] == "SUCCEEDED" and current["cleanupConfirmed"] is True, str(current)[:2500])
                    result["checks"].append({"name": "real-authority-job-esmini-record-readback", "passed": True,
                                             "receipt": current, "healthAndSceneReadMs": timings,
                                             "measurementScope": "local functional responsiveness, not contract performance"})
                    new_job = client.post("/api/v1/scene-export/esmini", json=reference, headers=auth)
                    check(new_job.status_code == 202, new_job.text)
                    cancellation = client.post(new_job.json()["cancelUrl"], headers=auth)
                    check(cancellation.status_code == 200, cancellation.text)
                    end = time.monotonic() + 15
                    while True:
                        cancelled = client.get(new_job.json()["statusUrl"], headers=auth).json()
                        if cancelled["status"] in ("SUCCEEDED", "FAILED", "TIMED_OUT", "CANCELLED"):
                            break
                        check(time.monotonic() < end, "cancellation cleanup not confirmed")
                        time.sleep(.02)
                    check(cancelled["status"] == "CANCELLED" and cancelled["cleanupConfirmed"] is True, str(cancelled)[:1200])
                    result["checks"].append({"name": "real-tool-cancellation-and-cleanup", "passed": True, "receipt": cancelled})
                (EVIDENCE / "http-results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
                print(json.dumps(result, ensure_ascii=False, indent=2))
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
