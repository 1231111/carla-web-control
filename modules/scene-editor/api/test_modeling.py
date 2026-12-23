"""Modeling workbench: parametric generation needs real Blender; skip honestly without it."""
import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from unittest import mock

os.environ.setdefault("SCENE_EDITOR_MODELING_HOME", tempfile.mkdtemp(prefix="awhil-modeling-test-"))

from fastapi.testclient import TestClient

from app.main import app
from app.modeling import ModelingError, blender_executable
from app.modeling_dynamics import DynamicsConfigError, build_snapshot, validate_dynamics

HEADERS = {"x-aw-user": "admin"}


def blender_available():
    try:
        blender_executable()
        return True
    except ModelingError:
        return False


class ModelingTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_specs_and_auth(self):
        self.assertEqual(self.client.get("/api/v1/scene-editor/modeling/specs").status_code, 401)
        response = self.client.get("/api/v1/scene-editor/modeling/specs", headers=HEADERS)
        self.assertEqual(response.status_code, 200)
        types = response.json()["data"]["types"]
        self.assertEqual(set(types), {"person", "vehicle", "traffic-light", "building", "obstacle"})
        dynamics = response.json()["data"]["dynamics"]
        self.assertEqual(dynamics["effectiveness"], "configured_not_applied")
        self.assertTrue(any(f["key"] == "massKg" for f in dynamics["fields"]))
        self.assertTrue(any(f["status"] == "needs-carla-source" for f in dynamics["readonlyFields"]))

    def test_param_range_rejected_not_clamped(self):
        response = self.client.post("/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
            "name": "过高行人", "type": "person", "route": "parametric", "params": {"height": 3.0}})
        self.assertEqual(response.status_code, 422)

    def test_vehicle_dynamics_validation_and_geometry_consistency(self):
        geometry = {"length": 4.7, "width": 1.86, "height": 1.48, "wheelbase": 2.8,
                    "track": 1.6, "wheelRadius": 0.33, "wheelWidth": 0.23}
        config = validate_dynamics({
            "targetCarlaVersion": "1.0", "source": "工程设计记录",
            "params": {"massKg": 1800, "centerOfMassM": {"x": 0.1, "z": 0.55},
                       "wheels": [{"position": "FL", "radiusM": 0.33,
                                   "frictionMultiplier": 1.0, "absEnabled": True}]},
        }, geometry)
        self.assertEqual(config["params"]["massKg"], 1800)
        with self.assertRaises(DynamicsConfigError):
            validate_dynamics({"targetCarlaVersion": "1.0", "source": "x",
                               "params": {"springRate": 30000}}, geometry)
        with self.assertRaises(DynamicsConfigError):
            validate_dynamics({"targetCarlaVersion": "0.9.16", "source": "x",
                               "params": {"dragCoefficient": 0.3}}, geometry)
        with self.assertRaises(DynamicsConfigError):
            validate_dynamics({"targetCarlaVersion": "1.0", "source": "x",
                               "params": {"wheels": [{"position": "FL", "radiusM": 0.4}]}}, geometry)
        snapshot = build_snapshot(model_id="mdl-test", version=2, geometry=geometry,
                                  dynamics=config, frozen_at="2026-12-23T00:00:00Z")
        self.assertEqual(snapshot["modelVersion"], 2)
        self.assertEqual(snapshot["effectiveness"], "configured_not_applied")
        self.assertEqual(len(snapshot["sha256"]), 64)

    @unittest.skipUnless(blender_available(), "Blender 未接入，车辆动力学全链未验证")
    def test_vehicle_dynamics_frozen_into_published_package_and_bind(self):
        created = self.client.post("/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
            "name": "动力学测试车", "type": "vehicle", "route": "parametric",
            "params": {"length": 4.7, "width": 1.86, "height": 1.48, "wheelbase": 2.8,
                       "track": 1.6, "wheelRadius": 0.33, "wheelWidth": 0.23},
            "dynamics": {"targetCarlaVersion": "1.0", "source": "工程设计记录",
                         "params": {"massKg": 1800, "dragCoefficient": 0.28,
                                    "centerOfMassM": {"x": 0.1, "y": 0, "z": 0.55},
                                    "wheels": [{"position": pos, "radiusM": 0.33,
                                                "frictionMultiplier": 1.0,
                                                "maxBrakeTorqueNm": 2400}
                                               for pos in ("FL", "FR", "RL", "RR")]}}})
        self.assertEqual(created.status_code, 201, created.text)
        draft = created.json()["data"]
        self.assertEqual(draft["dynamics"]["params"]["massKg"], 1800)
        submitted = self.client.post(
            f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/submit",
            headers={**HEADERS, "idempotency-key": "vehicle-dynamics-1"}, json={})
        self.assertEqual(submitted.json()["data"]["status"], "ready_for_review",
                         submitted.text)
        self.client.post(f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/review",
                         headers=HEADERS, json={"decision": "approved", "note": "测试签核"})
        published = self.client.post(
            f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/publish",
            headers=HEADERS, json={}).json()["data"]
        version = published["publishedVersion"]
        bound = self.client.post(
            f"/api/v1/scene-editor/modeling/published/{draft['modelId']}/v{version}/bind",
            headers=HEADERS, json={"scenarioId": "scene-1", "taskId": "task-1"})
        self.assertEqual(bound.status_code, 200, bound.text)
        data = bound.json()["data"]
        self.assertEqual(data["dynamicsSnapshot"]["modelId"], draft["modelId"])
        self.assertEqual(data["dynamicsSnapshot"]["modelVersion"], version)
        self.assertEqual(data["dynamicsSnapshot"]["params"]["massKg"], 1800)
        self.assertEqual(data["dynamicsBinding"]["snapshotSha256"],
                         data["dynamicsSnapshot"]["sha256"])
        self.assertIsNone(data["formalDynamicsBinding"])
        self.assertFalse(data["engineVerified"])

    @unittest.skipUnless(blender_available(), "Blender 未接入，参数化生成未验证")
    def test_parametric_person_full_loop(self):
        created = self.client.post("/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
            "name": "参数化行人", "type": "person", "route": "parametric",
            "params": {"height": 1.8, "build": 1.1, "animation": "walk"}})
        self.assertEqual(created.status_code, 201, created.text)
        draft = created.json()["data"]
        submitted = self.client.post(
            f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/submit",
            headers={**HEADERS, "idempotency-key": "test-submit-1"}, json={})
        self.assertEqual(submitted.status_code, 200, submitted.text)
        data = submitted.json()["data"]
        self.assertEqual(data["status"], "ready_for_review", data["validation"])
        self.assertTrue(data["validation"]["passed"])
        self.assertFalse(data["engineVerified"])
        # idempotent replay
        replay = self.client.post(
            f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/submit",
            headers={**HEADERS, "idempotency-key": "test-submit-1"}, json={})
        self.assertEqual(replay.json()["data"]["status"], "ready_for_review")
        reviewed = self.client.post(
            f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/review",
            headers=HEADERS, json={"decision": "approved", "note": "测试签核"})
        self.assertEqual(reviewed.json()["data"]["status"], "approved")
        published = self.client.post(
            f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/publish",
            headers=HEADERS, json={})
        self.assertEqual(published.json()["data"]["status"], "published")
        version = published.json()["data"]["publishedVersion"]
        bound = self.client.post(
            f"/api/v1/scene-editor/modeling/published/{draft['modelId']}/v{version}/bind",
            headers=HEADERS, json={"scenarioId": "scene-1"})
        self.assertEqual(bound.status_code, 200, bound.text)
        imported = self.client.post(
            f"/api/v1/scene-editor/modeling/published/{draft['modelId']}/v{version}/import-carla",
            headers=HEADERS, json={})
        self.assertEqual(imported.status_code, 501)
        self.assertFalse(imported.json()["engineVerified"])

    def test_blender_session_reference_guide_must_be_explicit_boolean(self):
        created = self.client.post("/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
            "name": "纯空白车辆", "type": "vehicle", "route": "blender", "params": {}})
        self.assertEqual(created.status_code, 201, created.text)
        draft = created.json()["data"]
        self.assertEqual(draft["blenderStartMode"], "blank-from-scratch")
        self.assertFalse(draft["referenceGuideUsed"])
        rejected = self.client.post(
            f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/blender-session",
            headers=HEADERS, json={"referenceGuide": "yes"})
        self.assertEqual(rejected.status_code, 422, rejected.text)

    @unittest.skipUnless(blender_available(), "Blender 未接入，纯空白从0建模未验证")
    def test_blank_from_scratch_all_types_has_no_template_content(self):
        from app.modeling import ModelingStore, run_blender_job
        store = ModelingStore()
        person_id = None
        for kind, label in (("person", "行人"), ("vehicle", "车辆"),
                            ("traffic-light", "交通灯"), ("building", "建筑"),
                            ("obstacle", "障碍物")):
            created = self.client.post("/api/v1/scene-editor/modeling/drafts",
                                       headers=HEADERS, json={
                                           "name": f"纯空白{label}", "type": kind,
                                           "route": "blender", "params": {}})
            self.assertEqual(created.status_code, 201, created.text)
            draft = created.json()["data"]
            if kind == "person":
                person_id = draft["id"]
            report = run_blender_job("blank", store.load(draft["id"]), store)
            self.assertEqual(report["startMode"], "blank-from-scratch")
            self.assertEqual(report["objectCount"], 0, report)
            self.assertEqual(report["collectionNames"], [], report)
            self.assertEqual(report["meshCount"], 0)
            self.assertEqual(report["bones"], [])
            self.assertEqual(report["empties"], [])
            self.assertEqual(report["collision"], [])
            self.assertFalse(report["referenceGuidePresent"])
            self.assertEqual(report["referenceObjects"], [])
        submitted = self.client.post(
            f"/api/v1/scene-editor/modeling/drafts/{person_id}/submit",
            headers=HEADERS, json={})
        self.assertEqual(submitted.status_code, 200, submitted.text)
        self.assertEqual(submitted.json()["data"]["status"], "validation_failed")

    @unittest.skipUnless(blender_available(), "Blender 未接入，辅助参考未验证")
    def test_optional_reference_guide_is_excluded_from_validation(self):
        from app.modeling import ModelingStore, run_blender_job
        created = self.client.post("/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
            "name": "辅助参考车辆", "type": "vehicle", "route": "blender", "params": {}})
        draft = created.json()["data"]
        store = ModelingStore()
        report = run_blender_job("reference", store.load(draft["id"]), store)
        self.assertEqual(report["startMode"], "reference-guide-optional")
        self.assertTrue(report["referenceGuidePresent"])
        self.assertTrue(report["referenceObjects"])
        self.assertEqual(report["meshCount"], 0)
        self.assertEqual(report["parts"], [])
        self.assertEqual(report["collision"], [])
        again = run_blender_job("add-reference", store.load(draft["id"]), store)
        self.assertEqual(again["referenceObjects"], report["referenceObjects"])
        submitted = self.client.post(
            f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/submit",
            headers=HEADERS, json={})
        self.assertEqual(submitted.status_code, 200, submitted.text)
        data = submitted.json()["data"]
        self.assertEqual(data["status"], "validation_failed")
        checks = {c["name"]: c for c in data["validation"]["checks"]}
        self.assertFalse(checks["网格存在"]["passed"])
        self.assertFalse(checks["碰撞体存在"]["passed"])
        self.assertFalse(checks["四轮部件"]["passed"])
        self.assertTrue(checks["辅助参考不计入模型"]["passed"])

    def test_ai_spec_validation_and_unconfigured_external_provider(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MESHY_API_KEY", None)
            os.environ.pop("TRIPO_API_KEY", None)
            specs = self.client.get("/api/v1/scene-editor/modeling/specs", headers=HEADERS)
            providers = specs.json()["data"]["aiProviders"]
            self.assertTrue(providers["local-agent"]["available"])
            self.assertFalse(providers["meshy"]["available"])
            self.assertFalse(providers["tripo"]["available"])
            missing_prompt = self.client.post(
                "/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
                    "name": "AI车", "type": "vehicle", "route": "ai", "params": {},
                    "aiSpec": {"provider": "local-agent"}})
            self.assertEqual(missing_prompt.status_code, 422, missing_prompt.text)
            bad_provider = self.client.post(
                "/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
                    "name": "AI车", "type": "vehicle", "route": "ai", "params": {},
                    "aiSpec": {"prompt": "红色轿车", "provider": "unknown"}})
            self.assertEqual(bad_provider.status_code, 422, bad_provider.text)
            created = self.client.post(
                "/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
                    "name": "Meshy车", "type": "vehicle", "route": "ai", "params": {},
                    "aiSpec": {"prompt": "a red sedan", "provider": "meshy"}})
            self.assertEqual(created.status_code, 201, created.text)
            draft = created.json()["data"]
            self.assertEqual(draft["aiSpec"]["provider"], "meshy")
            self.assertEqual(draft["aiPlan"], [])
            submitted = self.client.post(
                f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/submit",
                headers=HEADERS, json={})
            self.assertEqual(submitted.status_code, 501, submitted.text)
            self.assertIn("未配置", submitted.json()["message"])
            self.assertIn("MESHY_API_KEY", submitted.json()["message"])
            after = self.client.get(
                f"/api/v1/scene-editor/modeling/drafts/{draft['id']}",
                headers=HEADERS).json()["data"]
            self.assertNotEqual(after["status"], "ready_for_review")
            self.assertEqual(after["aiPlan"][0]["op"], "fetch_external")
            self.assertEqual(after["aiPlan"][0]["status"], "failed")
            self.assertFalse(after["sourceInfo"]["configured"])

    def test_upload_source_blend_revision_conflict_and_auth_compat(self):
        created = self.client.post("/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
            "name": "上传冲突车辆", "type": "vehicle", "route": "blender", "params": {}})
        draft = created.json()["data"]
        url = f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/source-blend"
        payload = b"BLENDER-test-source"
        conflict = self.client.put(url, headers={**HEADERS, "x-expected-revision": "99"},
                                   content=payload)
        self.assertEqual(conflict.status_code, 409, conflict.text)
        # X-AW-User plus a single Bearer token (session-injected shape) is accepted.
        uploaded = self.client.put(
            url, headers={**HEADERS, "authorization": "Bearer test-token",
                          "x-expected-revision": str(draft["revision"]),
                          "x-asset-sha256": hashlib.sha256(payload).hexdigest()},
            content=payload)
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        self.assertEqual(uploaded.json()["data"]["revision"], draft["revision"] + 1)
        stale = self.client.put(url, headers={**HEADERS,
                                              "x-expected-revision": str(draft["revision"])},
                                content=payload)
        self.assertEqual(stale.status_code, 409, stale.text)
        self.assertEqual(self.client.put(url, content=payload).status_code, 401)
        self.assertEqual(self.client.put(
            url, headers={"authorization": "Bearer test-token"}, content=payload).status_code, 401)

    def test_meshy_fetch_uses_official_api_and_never_stores_key(self):
        from app import modeling_ai
        glb = b"glTF" + b"\x02\x00\x00\x00" + b"fake-glb-body"
        responses = [
            {"result": "preview-1"},
            {"status": "SUCCEEDED", "model_urls": {"glb": "https://example.invalid/p.glb"}},
            {"result": "refine-1"},
            {"status": "SUCCEEDED", "model_urls": {"glb": "https://example.invalid/r.glb"}},
        ]
        seen = []

        class FakeResponse:
            def __init__(self, body):
                self.body = body
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, size=-1):
                if size == -1:
                    body, self.body = self.body, b""
                    return body
                body, self.body = self.body[:size], self.body[size:]
                return body

        def fake_urlopen(request, timeout=None):
            seen.append((request.full_url, request.headers.get("Authorization")))
            if request.full_url.startswith("https://example.invalid/"):
                return FakeResponse(glb)
            return FakeResponse(json.dumps(responses.pop(0)).encode())

        dest = os.path.join(tempfile.mkdtemp(prefix="awhil-meshy-"), "model.glb")
        with mock.patch.dict(os.environ, {"MESHY_API_KEY": "secret-test-key",
                                          "SCENE_EDITOR_MODELING_AI_POLL_SECONDS": "0"}), \
                mock.patch.object(modeling_ai.urllib.request, "urlopen", fake_urlopen):
            from pathlib import Path
            info = modeling_ai.fetch_external_glb("meshy", "a red sedan", Path(dest))
        self.assertEqual(info["provider"], "meshy")
        self.assertEqual(info["taskId"], "refine-1")
        self.assertNotIn("secret-test-key", json.dumps(info))
        self.assertTrue(all(auth == "Bearer secret-test-key" for _url, auth in seen[:4]))
        with open(dest, "rb") as stream:
            self.assertEqual(stream.read(4), b"glTF")

    @unittest.skipUnless(blender_available(), "Blender 未接入，AI 本地智能体未验证")
    def test_ai_local_agent_vehicle_person_traffic_light_and_glb(self):
        cases = [
            ("vehicle", "AI红色SUV", "红色SUV，车长4.9米",
             lambda d: (self.assertEqual(d["params"]["length"], 4.9),
                        self.assertEqual(d["params"]["height"], 1.72),
                        self.assertEqual(d["params"]["color"], "#b91c1c"))),
            ("person", "AI跑步行人", "高个行人跑步，身高1.82米",
             lambda d: (self.assertEqual(d["params"]["height"], 1.82),
                        self.assertEqual(d["params"]["animation"], "run"))),
            ("traffic-light", "AI双灯头", "双灯头交通灯，杆高5米",
             lambda d: (self.assertEqual(d["params"]["headCount"], 2),
                        self.assertEqual(d["params"]["poleHeight"], 5.0))),
        ]
        vehicle_id = None
        for kind, name, prompt, check_params in cases:
            created = self.client.post(
                "/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
                    "name": name, "type": kind, "route": "ai", "params": {},
                    "aiSpec": {"prompt": prompt, "provider": "local-agent"}})
            self.assertEqual(created.status_code, 201, created.text)
            draft = created.json()["data"]
            if kind == "vehicle":
                vehicle_id = draft["id"]
            submitted = self.client.post(
                f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/submit",
                headers=HEADERS, json={})
            self.assertEqual(submitted.status_code, 200, submitted.text)
            data = submitted.json()["data"]
            self.assertEqual(data["status"], "ready_for_review", data["validation"])
            check_params(data)
            self.assertEqual(data["sourceInfo"]["provider"], "local-agent")
            ops = [step["op"] for step in data["aiPlan"]]
            self.assertIn("validate_model", ops)
            self.assertTrue(all(step["status"] == "succeeded" or step["op"] == "validate_model"
                                for step in data["aiPlan"]), data["aiPlan"])
            report = data["validation"]["report"]
            self.assertTrue(report["semanticValidation"]["passed"], report["semanticValidation"])
            if kind == "vehicle":
                self.assertIn("set_vehicle_dimensions", ops)
                self.assertIn("separate_wheels", ops)
                self.assertEqual(report["wheelPositions"]["FL"], [1.425, 0.825, 0.36])
                self.assertAlmostEqual(report["dimensions"][0], 4.9, delta=0.08)
            if kind == "person":
                self.assertIn("create_pedestrian_skeleton", ops)
                self.assertIn("add_animation", ops)
                self.assertIn("hips", report["bones"])
                self.assertIn("run", [a["name"] for a in report["animations"]])
                self.assertAlmostEqual(report["dimensions"][2], 1.82, delta=0.08)
            if kind == "traffic-light":
                self.assertIn("separate_traffic_lights", ops)
                lamps = [p for p in report["parts"] if p.startswith("lamp_")]
                self.assertEqual(len(lamps), 6, lamps)
                positions = report["lampPositions"]
                self.assertGreater(positions["lamp_red_0"][2], positions["lamp_yellow_0"][2])
                self.assertGreater(positions["lamp_yellow_0"][2], positions["lamp_green_0"][2])
            glb = self.client.get(
                f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/model.glb", headers=HEADERS)
            self.assertEqual(glb.status_code, 200, glb.text)
            self.assertEqual(glb.content[:4], b"glTF")
            self.assertEqual(glb.headers["x-model-sha256"],
                             hashlib.sha256(glb.content).hexdigest())
        package = self.client.get(
            f"/api/v1/scene-editor/modeling/drafts/{vehicle_id}/package", headers=HEADERS)
        self.assertEqual(package.status_code, 200, package.text)
        with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        self.assertEqual(manifest["sourceRoute"], "ai")
        self.assertEqual(manifest["aiSpec"]["provider"], "local-agent")
        self.assertTrue(manifest["aiPlan"])
        self.assertEqual(manifest["sourceInfo"]["provider"], "local-agent")

    @unittest.skipUnless(blender_available(), "Blender 未接入，外部 GLB 工程化未验证")
    def test_external_glb_is_engineered_and_repaired_in_blender(self):
        # A plain obstacle GLB stands in for a provider mesh: wrong envelope,
        # no wheels, no vehicle collision. Engineering must repair all three.
        obstacle = self.client.post("/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
            "name": "外部网格来源", "type": "obstacle", "route": "parametric", "params": {}})
        obstacle_id = obstacle.json()["data"]["id"]
        self.client.post(f"/api/v1/scene-editor/modeling/drafts/{obstacle_id}/submit",
                         headers=HEADERS, json={})
        source_glb = self.client.get(
            f"/api/v1/scene-editor/modeling/drafts/{obstacle_id}/model.glb",
            headers=HEADERS).content
        self.assertEqual(source_glb[:4], b"glTF")

        def fake_fetch(provider, prompt, dest):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(source_glb)
            return {"provider": provider, "prompt": prompt, "taskId": "test-task",
                    "downloadedBytes": len(source_glb),
                    "sha256": hashlib.sha256(source_glb).hexdigest()}

        created = self.client.post("/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
            "name": "Tripo工程化车", "type": "vehicle", "route": "ai", "params": {},
            "aiSpec": {"prompt": "a sedan", "provider": "tripo"}})
        draft = created.json()["data"]
        with mock.patch("app.modeling_routes.fetch_external_glb", fake_fetch):
            submitted = self.client.post(
                f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/submit",
                headers=HEADERS, json={})
        self.assertEqual(submitted.status_code, 200, submitted.text)
        data = submitted.json()["data"]
        self.assertEqual(data["status"], "ready_for_review", data["validation"])
        ops = [step["op"] for step in data["aiPlan"]]
        self.assertEqual(ops[0], "fetch_external")
        self.assertIn("import_external", ops)
        self.assertIn("inspect_external", ops)
        self.assertIn("separate_wheels", ops)
        report = data["validation"]["report"]
        self.assertEqual(sorted(report["wheelPositions"]), ["FL", "FR", "RL", "RR"])
        self.assertAlmostEqual(report["dimensions"][0], 4.7, delta=0.08)
        self.assertAlmostEqual(report["dimensions"][2], 1.48, delta=0.08)
        self.assertTrue(report["collision"])
        package = self.client.get(
            f"/api/v1/scene-editor/modeling/drafts/{draft['id']}/package", headers=HEADERS)
        with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
            self.assertIn("external-source.glb", archive.namelist())
            manifest = json.loads(archive.read("manifest.json"))
        self.assertEqual(manifest["sourceInfo"]["provider"], "tripo")
        self.assertTrue(manifest["aiPlan"])


    @unittest.skipUnless(blender_available(), "Blender 未接入，自动修复未验证")
    def test_ai_plan_auto_repairs_wrong_wheelbase_and_records_steps(self):
        from app.modeling import ModelingStore, run_blender_job
        created = self.client.post("/api/v1/scene-editor/modeling/drafts", headers=HEADERS, json={
            "name": "自动修复车", "type": "vehicle", "route": "ai", "params": {},
            "aiSpec": {"prompt": "轿车", "provider": "local-agent"}})
        draft = created.json()["data"]
        store = ModelingStore()
        plan = [{"op": "build_base", "args": {}, "detail": "生成基础部件"},
                {"op": "set_wheelbase", "args": {"wheelbase": 2.0},
                 "detail": "故意写错轴距以验证自动修复"},
                {"op": "validate_model", "args": {}, "detail": "语义校验"}]
        report = run_blender_job("ai", store.load(draft["id"]), store, {"aiPlan": plan})
        steps = report["aiPlan"]
        repairs = [step for step in steps if step.get("repairFor") == "轮位轴距"]
        self.assertTrue(repairs, steps)
        self.assertEqual(repairs[0]["op"], "set_wheelbase")
        self.assertEqual(repairs[0]["status"], "succeeded")
        self.assertTrue(report["aiValidation"]["passed"], report["aiValidation"])
        self.assertEqual(report["wheelPositions"]["FL"][0], 1.4)


if __name__ == "__main__":
    unittest.main()
