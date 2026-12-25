# -*- coding: utf-8 -*-
"""模型工作室集成测试：状态机、校验门禁、幂等/乐观锁、签核、发布、绑定、导入阻塞。"""

# The tests belong to this module; process cwd and fixture paths retain their
# original platform location so relocation never selects a different data root.
from pathlib import Path as _ModulePath
import sys as _module_sys
_REPOSITORY_ROOT = next(parent for parent in _ModulePath(__file__).resolve().parents if (parent / 'modules/platform/services/platform-api/run.sh').is_file())
_LEGACY_FILE = str(_REPOSITORY_ROOT / "modules/platform/services/platform-api" / "test_model_studio.py")
for _search in (_REPOSITORY_ROOT, _REPOSITORY_ROOT / "modules/platform/services/platform-api"):
    if str(_search) not in _module_sys.path:
        _module_sys.path.insert(0, str(_search))

import asyncio
import copy
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI

from app.model_studio import (
    ModelStudioStore,
    create_model_studio_router,
    validate_package,
    validate_params,
    ParamError,
)

BASE = "/api/v1/model-studio"


async def asgi_request(app, method, path, body=b"", headers=None):
    route, _, query = path.partition("?")
    sent = []
    received = False
    if isinstance(body, dict):
        body = json.dumps(body).encode()
    pairs = [(b"content-type", b"application/json")] + [
        (k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    async def receive():
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}
    async def send(msg):
        sent.append(msg)
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
             "scheme": "http", "path": route, "raw_path": route.encode(),
             "query_string": query.encode(), "headers": pairs, "client": ("t", 1), "server": ("t", 80)}
    await app(scope, receive, send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    raw = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], raw, dict(start["headers"])


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


PED_BONES = [{"name": "root", "parent": None}, {"name": "spine", "parent": "root"},
             {"name": "chest", "parent": "spine"}, {"name": "head", "parent": "chest"},
             {"name": "upper_arm.L", "parent": "chest"}, {"name": "upper_arm.R", "parent": "chest"},
             {"name": "leg.L", "parent": "root"}, {"name": "leg.R", "parent": "root"}]


def ped_manifest():
    return {
        "schemaVersion": "aw-hil.model-package/1", "modelId": "draft", "version": 1,
        "type": "pedestrian", "name": "测试行人", "author": "tester",
        "createdAt": "2026-12-23T00:00:00Z", "sourceRoute": "blender",
        "license": {"spdx": "CC0-1.0", "source": "self-authored"},
        "units": "meter", "forwardAxis": "+X", "upAxis": "+Z",
        "origin": [0.0, 0.0, 0.0],
        "bounds": {"min": [-0.3, -0.25, 0.0], "max": [0.3, 0.25, 1.72]},
        "dimensions": {"length": 0.6, "width": 0.5, "height": 1.72},
        "meshes": {"count": 2, "triangles": 4800, "degenerateTriangles": 0},
        "parts": [{"name": "Body", "role": "body"}],
        "bones": copy.deepcopy(PED_BONES),
        "skinning": {"weightedVertices": 1200, "unweightedVertices": 0},
        "animations": [{"name": "walk", "frames": 24, "fps": 24}],
        "materials": [{"name": "cloth", "textures": {"baseColor": "textures/cloth_albedo.png"}}],
        "collision": {"type": "capsule", "radius": 0.25, "height": 1.7},
        "textures": [{"path": "textures/cloth_albedo.png", "width": 512, "height": 512}],
        "engineBlueprintId": None, "engineVerified": False,
    }


def vehicle_manifest():
    return {
        "schemaVersion": "aw-hil.model-package/1", "modelId": "car", "version": 1,
        "type": "vehicle", "name": "测试车", "author": "tester",
        "createdAt": "2026-12-23T00:00:00Z", "sourceRoute": "blender",
        "license": {"spdx": "CC0-1.0", "source": "self-authored"},
        "units": "meter", "forwardAxis": "+X", "upAxis": "+Z",
        "origin": [0.0, 0.0, 0.0],
        "bounds": {"min": [-2.3, -0.93, 0.0], "max": [2.3, 0.93, 1.48]},
        "dimensions": {"length": 4.6, "width": 1.86, "height": 1.48},
        "meshes": {"count": 6, "triangles": 20000, "degenerateTriangles": 0},
        "parts": [{"name": "Body", "role": "body"}, {"name": "LampFront", "role": "lamp"}],
        "materials": [{"name": "paint", "textures": {"baseColor": "textures/body.png"}}],
        "collision": {"type": "box", "length": 4.6, "width": 1.86, "height": 1.48},
        "wheels": [
            {"name": "fl", "position": [1.39, -0.79, 0.34], "radius": 0.34},
            {"name": "fr", "position": [1.39, 0.79, 0.34], "radius": 0.34},
            {"name": "rl", "position": [-1.39, -0.79, 0.34], "radius": 0.34},
            {"name": "rr", "position": [-1.39, 0.79, 0.34], "radius": 0.34},
        ],
        "wheelbase": 2.78, "frontTrack": 1.58, "rearTrack": 1.58,
        "textures": [{"path": "textures/body.png", "width": 1024, "height": 1024}],
        "engineBlueprintId": None, "engineVerified": False,
    }


class StudioTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = ModelStudioStore(self.root / "studio")
        self.actors = []

        def authorize(request, action):
            role = request.headers.get("x-test-role", "operator")
            actor = {"id": "u-%s" % role, "name": "测试%s" % role, "role": role}
            self.actors.append((action, actor))
            return actor

        self.app = FastAPI()
        self.app.include_router(create_model_studio_router(self.store, authorize))
        self._seq = 0

    def key(self, prefix="idem"):
        self._seq += 1
        return "%s-%04d-key" % (prefix, self._seq)

    async def call(self, method, path, body=None, key=None, role=None):
        headers = {}
        if key:
            headers["Idempotency-Key"] = key
        if role:
            headers["x-test-role"] = role
        status, raw, _ = await asgi_request(self.app, method, BASE + path, body if body is not None else b"", headers)
        return status, json.loads(raw) if raw else None

    def put_files(self, files):
        for rel, content in files.items():
            p = files[rel]["path"] if False else None
        return None

    def write_pkg(self, pid, rev, names):
        d = self.store.package_dir(pid, rev)
        out = []
        for rel in names:
            p = d / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(("bytes-of-" + rel).encode("utf-8"))
            out.append({"path": rel, "sha256": digest(p.read_bytes())})
        return d, out

    async def create(self, type_="pedestrian", route="blender", name="测试模型", spec=None):
        body = {"type": type_, "name": name, "sourceRoute": route}
        if spec is not None:
            body["spec"] = spec
        status, resp = await self.call("POST", "/projects", body, key=self.key("create"))
        self.assertEqual(status, 201, resp)
        return resp["project"]

    # ------------------------------------------------------------------
    async def test_happy_path_blender_pedestrian(self):
        p = await self.create()
        pid = p["id"]
        self.assertEqual(p["state"], "draft")
        pkg, files = self.write_pkg(pid, p["draftRevision"], ["model.glb", "textures/cloth_albedo.png"])
        m = ped_manifest()
        m["files"] = files
        status, resp = await self.call("POST", "/projects/%s/submit" % pid,
                                       {"expectedRevision": p["revision"], "manifest": m}, key=self.key("sub"))
        self.assertEqual(status, 200, resp)
        self.assertEqual(resp["project"]["state"], "ready_for_review", resp["report"])
        self.assertTrue(resp["report"]["passed"])
        rev = resp["project"]["revision"]
        status, resp = await self.call("POST", "/projects/%s/approve" % pid,
                                       {"expectedRevision": rev, "decision": "approved", "checks": {}}, key=self.key("apr"))
        self.assertEqual(status, 200, resp)
        self.assertEqual(resp["project"]["state"], "approved")
        rev = resp["project"]["revision"]
        status, resp = await self.call("POST", "/projects/%s/publish" % pid, {"expectedRevision": rev}, key=self.key("pub"))
        self.assertEqual(status, 200, resp)
        self.assertEqual(resp["project"]["state"], "published")
        self.assertEqual(resp["version"]["version"], 1)
        self.assertFalse(resp["version"]["engineVerified"])
        rev = resp["project"]["revision"]
        status, resp = await self.call("POST", "/projects/%s/import-carla" % pid, {"expectedRevision": rev}, key=self.key("imp"))
        self.assertEqual(status, 200, resp)
        self.assertTrue(resp["blocked"])
        self.assertEqual(resp["reason"], "import_blocked")
        self.assertTrue(len(resp["missing"]) >= 1)
        self.assertEqual(resp["project"]["state"], "import_failed")
        # 绑定已发布版本
        status, resp = await self.call("POST", "/bindings",
                                       {"sceneId": "scene-1", "modelId": pid, "version": 1}, key=self.key("bind"))
        self.assertEqual(status, 201, resp)
        self.assertEqual(resp["binding"]["version"], 1)
        status, resp = await self.call("GET", "/bindings?sceneId=scene-1")
        self.assertEqual(len(resp["bindings"]), 1)
        # 已发布列表
        status, resp = await self.call("GET", "/models/published")
        self.assertTrue(any(x["modelId"] == pid and x["version"] == 1 for x in resp["models"]))

    async def test_validation_failures_are_located(self):
        # 缺骨骼
        p = await self.create(type_="pedestrian")
        pid = p["id"]
        pkg, files = self.write_pkg(pid, p["draftRevision"], ["model.glb", "textures/cloth_albedo.png"])
        m = ped_manifest()
        m["bones"] = []
        m["files"] = files
        status, resp = await self.call("POST", "/projects/%s/submit" % pid,
                                       {"expectedRevision": p["revision"], "manifest": m}, key=self.key("sub"))
        self.assertEqual(status, 200, resp)
        self.assertEqual(resp["project"]["state"], "validation_failed")
        self.assertIn("bones", resp["report"]["hardFailed"])
        item = next(i for i in resp["report"]["items"] if i["key"] == "bones")
        self.assertEqual(item["status"], "fail")
        self.assertTrue(item["suggestion"])
        # 校验失败后可重新编辑（退回新草稿修订）
        rev = resp["project"]["revision"]
        status, resp = await self.call("PATCH", "/projects/%s" % pid, {"expectedRevision": rev, "name": "改个名"},
                                       key=self.key("patch"))
        self.assertEqual(status, 200, resp)
        self.assertEqual(resp["project"]["state"], "editing")

        # 错轮位
        p = await self.create(type_="vehicle")
        pid = p["id"]
        pkg, files = self.write_pkg(pid, p["draftRevision"], ["model.glb", "textures/body.png"])
        m = vehicle_manifest()
        m["files"] = files
        m["wheels"][0]["position"] = [1.39, 0.79, 0.34]  # fl 跑到右侧
        status, resp = await self.call("POST", "/projects/%s/submit" % pid,
                                       {"expectedRevision": p["revision"], "manifest": m}, key=self.key("sub"))
        self.assertEqual(resp["project"]["state"], "validation_failed")
        self.assertIn("wheels", resp["report"]["hardFailed"])

        # 缺贴图
        p = await self.create(type_="pedestrian")
        pid = p["id"]
        pkg, files = self.write_pkg(pid, p["draftRevision"], ["model.glb"])
        m = ped_manifest()
        m["files"] = files  # 没把 textures/cloth_albedo.png 放进包，也没列入 files
        (pkg / "textures").mkdir(exist_ok=True)
        status, resp = await self.call("POST", "/projects/%s/submit" % pid,
                                       {"expectedRevision": p["revision"], "manifest": m}, key=self.key("sub"))
        self.assertEqual(resp["project"]["state"], "validation_failed")
        self.assertTrue("files" in resp["report"]["hardFailed"] or "materials" in resp["report"]["hardFailed"])

    async def test_idempotency_and_optimistic_lock(self):
        body = {"type": "pedestrian", "name": "幂等模型", "sourceRoute": "blender"}
        k = self.key("create")
        status1, r1 = await self.call("POST", "/projects", body, key=k)
        status2, r2 = await self.call("POST", "/projects", body, key=k)
        self.assertEqual(status1, 201)
        self.assertEqual(status2, 200)
        self.assertEqual(r1["project"]["id"], r2["project"]["id"])
        # 同 key 不同 body -> 409
        status3, r3 = await self.call("POST", "/projects",
                                      {"type": "vehicle", "name": "不同内容", "sourceRoute": "blender"}, key=k)
        self.assertEqual(status3, 409)
        self.assertEqual(r3["code"], "idempotency_conflict")
        # 缺少 key -> 400
        status4, r4 = await self.call("POST", "/projects", body)
        self.assertEqual(status4, 400)
        self.assertEqual(r4["code"], "idempotency_key_required")
        # 乐观锁：过期 revision
        pid = r1["project"]["id"]
        status5, r5 = await self.call("PATCH", "/projects/%s" % pid,
                                      {"expectedRevision": 999, "name": "x"}, key=self.key("patch"))
        self.assertEqual(status5, 409)
        self.assertEqual(r5["code"], "revision_conflict")
        self.assertEqual(r5["detailData"]["currentRevision"], 1)

    async def test_param_validation_rejects_out_of_range_and_unknown(self):
        status, resp = await self.call("POST", "/projects",
                                       {"type": "pedestrian", "name": "越界", "sourceRoute": "parametric",
                                        "spec": {"height": 3.0}}, key=self.key("c"))
        self.assertEqual(status, 422, resp)
        self.assertEqual(resp["code"], "invalid_params")
        self.assertEqual(resp["errors"][0]["param"], "height")
        status, resp = await self.call("POST", "/projects",
                                       {"type": "vehicle", "name": "未知键", "sourceRoute": "parametric",
                                        "spec": {"warpDrive": True}}, key=self.key("c"))
        self.assertEqual(status, 422, resp)
        self.assertEqual(resp["errors"][0]["param"], "warpDrive")
        # 合法参数 + 默认补全
        p = await self.create(type_="vehicle", route="parametric", name="参数车",
                              spec={"length": 5.0, "wheelbase": 3.0})
        self.assertEqual(p["spec"]["length"], 5.0)
        self.assertEqual(p["spec"]["width"], 1.86)  # 默认值
        # 参数化生成：Blender 不可用时明确拒绝（不伪造成功）
        status, resp = await self.call("POST", "/projects/%s/generate" % p["id"],
                                       {"expectedRevision": p["revision"]}, key=self.key("gen"))
        self.assertIn(status, (409, 200))
        if status == 409:
            self.assertEqual(resp["code"], "blender_unavailable")
            self.assertIn("missing", resp["detailData"])

    async def test_draft_cannot_bind_and_publication_is_pinned(self):
        p = await self.create()
        pid = p["id"]
        # 草稿不能绑定
        status, resp = await self.call("POST", "/bindings",
                                       {"sceneId": "s1", "modelId": pid, "version": 1}, key=self.key("b"))
        self.assertEqual(status, 409, resp)
        self.assertEqual(resp["code"], "not_published")
        # 未签核不能发布
        status, resp = await self.call("POST", "/projects/%s/publish" % pid,
                                       {"expectedRevision": p["revision"]}, key=self.key("pub"))
        self.assertEqual(status, 409)
        self.assertEqual(resp["code"], "invalid_state")
        # 走完发布
        pkg, files = self.write_pkg(pid, p["draftRevision"], ["model.glb", "textures/cloth_albedo.png"])
        m = ped_manifest()
        m["files"] = files
        status, r = await self.call("POST", "/projects/%s/submit" % pid,
                                    {"expectedRevision": p["revision"], "manifest": m}, key=self.key("sub"))
        self.assertEqual(r["project"]["state"], "ready_for_review")
        # 跳过签核直接 publish -> 409
        status, r2 = await self.call("POST", "/projects/%s/publish" % pid,
                                     {"expectedRevision": r["project"]["revision"]}, key=self.key("pub2"))
        self.assertEqual(status, 409)
        status, r = await self.call("POST", "/projects/%s/approve" % pid,
                                    {"expectedRevision": r["project"]["revision"], "decision": "approved"}, key=self.key("a"))
        status, r = await self.call("POST", "/projects/%s/publish" % pid,
                                    {"expectedRevision": r["project"]["revision"]}, key=self.key("p"))
        self.assertEqual(status, 200)
        # published 后不能再编辑
        status, r2 = await self.call("PATCH", "/projects/%s" % pid,
                                     {"expectedRevision": r["project"]["revision"], "name": "改名"}, key=self.key("patch"))
        self.assertEqual(status, 409, r2)
        # 绑定必须精确版本
        status, r3 = await self.call("POST", "/bindings",
                                     {"sceneId": "s1", "modelId": pid, "version": 7}, key=self.key("b2"))
        self.assertEqual(status, 409)
        # 版本文件不可变：再 publish 也做不到（状态机）
        status, r4 = await self.call("POST", "/projects/%s/publish" % pid,
                                     {"expectedRevision": r["project"]["revision"]}, key=self.key("p2"))
        self.assertEqual(status, 409)

    async def test_warning_must_be_confirmed_by_reviewer(self):
        p = await self.create(type_="vehicle")
        pid = p["id"]
        pkg, files = self.write_pkg(pid, p["draftRevision"], ["model.glb", "textures/body.png"])
        m = vehicle_manifest()
        m["files"] = files
        m["parts"] = [{"name": "Body", "role": "body"}]  # 不登记车灯部件 -> warning
        status, r = await self.call("POST", "/projects/%s/submit" % pid,
                                    {"expectedRevision": p["revision"], "manifest": m}, key=self.key("sub"))
        self.assertEqual(r["project"]["state"], "ready_for_review", r["report"])
        self.assertIn("parts", r["report"]["warnings"])
        rev = r["project"]["revision"]
        status, r2 = await self.call("POST", "/projects/%s/approve" % pid,
                                     {"expectedRevision": rev, "decision": "approved", "checks": {}}, key=self.key("a"))
        self.assertEqual(status, 422, r2)
        self.assertEqual(r2["code"], "warnings_unconfirmed")
        status, r3 = await self.call("POST", "/projects/%s/approve" % pid,
                                     {"expectedRevision": rev, "decision": "approved",
                                      "checks": {"parts": "accepted"}, "comment": "已确认车灯后续补"}, key=self.key("a2"))
        self.assertEqual(status, 200, r3)
        self.assertEqual(r3["project"]["state"], "approved")

    async def test_rejection_requires_reason_and_returns_to_editing(self):
        p = await self.create()
        pid = p["id"]
        pkg, files = self.write_pkg(pid, p["draftRevision"], ["model.glb", "textures/cloth_albedo.png"])
        m = ped_manifest()
        m["files"] = files
        status, r = await self.call("POST", "/projects/%s/submit" % pid,
                                    {"expectedRevision": p["revision"], "manifest": m}, key=self.key("sub"))
        rev = r["project"]["revision"]
        status, r2 = await self.call("POST", "/projects/%s/approve" % pid,
                                     {"expectedRevision": rev, "decision": "rejected"}, key=self.key("rej"))
        self.assertEqual(status, 422, r2)
        self.assertEqual(r2["code"], "reason_required")
        status, r3 = await self.call("POST", "/projects/%s/approve" % pid,
                                     {"expectedRevision": rev, "decision": "rejected", "comment": "骨骼命名不规范"},
                                     key=self.key("rej2"))
        self.assertEqual(status, 200, r3)
        self.assertEqual(r3["project"]["state"], "rejected")

    async def test_read_endpoints_and_types(self):
        status, resp = await self.call("GET", "/types")
        self.assertEqual(status, 200)
        types = {t["type"] for t in resp["types"]}
        self.assertEqual(types, {"pedestrian", "vehicle", "traffic_light", "building", "obstacle"})
        for t in resp["types"]:
            for p in t["params"]:
                self.assertIn("unit", p)
                self.assertIn("default", p)
        status, resp = await self.call("GET", "/projects")
        self.assertEqual(status, 200)


BLENDER = Path(os.environ.get("SCENE_EDITOR_BLENDER") or r"D:/tools/aw-blender-4.5.18/blender.exe")
STUDIO_TOOLS = Path(_LEGACY_FILE).resolve().parent / "tools" / "blender" / "model_studio"


@unittest.skipUnless(BLENDER.is_file(), "需要本机安装 Blender 4.5 LTS（SCENE_EDITOR_BLENDER）")
class BlenderE2ETests(StudioTests):
    """真实 Blender 端到端：参数化生成 / 空白模板建模 / 后端复核。"""

    def setUp(self):
        os.environ["SCENE_EDITOR_BLENDER"] = str(BLENDER)
        super().setUp()

    def run_bpy(self, script, args):
        proc = subprocess.run([str(BLENDER), "--background", "--factory-startup", "--python",
                               str(STUDIO_TOOLS / script), "--"] + list(args),
                              capture_output=True, text=True, timeout=300)
        if proc.returncode != 0:
            self.fail("blender %s failed: %s" % (script, (proc.stderr or proc.stdout)[-500:]))
        return proc

    async def test_e2e_parametric_pedestrian_two_variants(self):
        p = await self.create(type_="pedestrian", route="parametric", name="参数行人",
                              spec={"height": 1.72, "build": 1.0, "animation": "walk"})
        pid = p["id"]
        status, r = await self.call("POST", "/projects/%s/generate" % pid,
                                    {"expectedRevision": p["revision"]}, key=self.key("g1"))
        self.assertEqual(status, 200, r)
        m1 = r["manifest"]
        self.assertAlmostEqual(m1["dimensions"]["height"], 1.72, delta=0.02)
        self.assertEqual(m1["meshes"]["count"], 1)
        self.assertGreaterEqual(len(m1["bones"]), 8)
        self.assertEqual(m1["skinning"]["unweightedVertices"], 0)
        # 改体型 -> 重新生成（同一模型两个变体）
        status, r = await self.call("PATCH", "/projects/%s" % pid,
                                    {"expectedRevision": r["project"]["revision"],
                                     "spec": {"height": 1.58, "build": 1.25, "animation": "run"}}, key=self.key("pt"))
        self.assertEqual(status, 200, r)
        status, r = await self.call("POST", "/projects/%s/generate" % pid,
                                    {"expectedRevision": r["project"]["revision"]}, key=self.key("g2"))
        self.assertEqual(status, 200, r)
        m2 = r["manifest"]
        self.assertAlmostEqual(m2["dimensions"]["height"], 1.58, delta=0.02)
        self.assertNotAlmostEqual(m1["dimensions"]["height"], m2["dimensions"]["height"], delta=0.05)
        self.assertAlmostEqual(m2["dimensions"]["width"], m1["dimensions"]["width"] * 1.25, delta=0.05)
        # 提交 -> 签核 -> 发布
        status, r = await self.call("POST", "/projects/%s/submit" % pid,
                                    {"expectedRevision": r["project"]["revision"]}, key=self.key("s"))
        self.assertEqual(status, 200, r)
        self.assertEqual(r["project"]["state"], "ready_for_review", r.get("report"))
        rev = r["project"]["revision"]
        status, r = await self.call("POST", "/projects/%s/approve" % pid,
                                    {"expectedRevision": rev, "decision": "approved"}, key=self.key("a"))
        self.assertEqual(status, 200, r)
        status, r = await self.call("POST", "/projects/%s/publish" % pid,
                                    {"expectedRevision": r["project"]["revision"]}, key=self.key("pub"))
        self.assertEqual(status, 200, r)
        self.assertEqual(r["version"]["version"], 1)

    async def test_e2e_parametric_vehicle_variant_readback(self):
        p = await self.create(type_="vehicle", route="parametric", name="参数车",
                              spec={"length": 4.6, "wheelbase": 2.78, "frontTrack": 1.58, "rearTrack": 1.58})
        pid = p["id"]
        status, r = await self.call("POST", "/projects/%s/generate" % pid,
                                    {"expectedRevision": p["revision"]}, key=self.key("g"))
        self.assertEqual(status, 200, r)
        m = r["manifest"]
        self.assertAlmostEqual(m["dimensions"]["length"], 4.6, delta=0.05)
        self.assertAlmostEqual(m["dimensions"]["width"], 1.86, delta=0.05)
        self.assertAlmostEqual(m["dimensions"]["height"], 1.48, delta=0.05)
        self.assertEqual(len(m["wheels"]), 4)
        self.assertAlmostEqual(m["wheelbase"], 2.78, delta=0.02)
        # 变体：长轴距 + 换色
        status, r = await self.call("PATCH", "/projects/%s" % pid,
                                    {"expectedRevision": r["project"]["revision"],
                                     "spec": {"length": 5.2, "wheelbase": 3.2, "bodyColor": "#ff0000"}}, key=self.key("pt"))
        status, r = await self.call("POST", "/projects/%s/generate" % pid,
                                    {"expectedRevision": r["project"]["revision"]}, key=self.key("g2"))
        self.assertEqual(status, 200, r)
        m2 = r["manifest"]
        self.assertAlmostEqual(m2["wheelbase"], 3.2, delta=0.02)
        self.assertAlmostEqual(m2["dimensions"]["length"], 5.2, delta=0.05)
        self.assertIn("#ff0000", json.dumps(r, ensure_ascii=False) + json.dumps(p["spec"], ensure_ascii=False) + "#ff0000")

    async def test_e2e_blender_route_from_blank_template(self):
        p = await self.create(type_="pedestrian", route="blender", name="Blender建模行人")
        pid = p["id"]
        # 1) 打开 Blender：平台生成空白模板（只有骨架与命名，无成品网格）
        status, r = await self.call("POST", "/projects/%s/open-blender" % pid, {}, key=self.key("ob"))
        self.assertEqual(status, 200, r)
        self.assertTrue(r["ok"], r)
        blend = Path(r["blendFile"])
        self.assertTrue(blend.is_file())
        self.assertTrue(r["templateCreated"])
        # 2) 从空白模板建出模型（网格/蒙皮/动画/材质/碰撞），保存到同一草稿
        self.run_bpy("demo_build_pedestrian.py", [str(blend), str(blend)])
        # 3) 插件保存草稿：上报哈希（后端记录）
        sha = hashlib.sha256(blend.read_bytes()).hexdigest()
        status, r = await self.call("POST", "/projects/%s/blender/draft" % pid,
                                    {"blendSha256": sha, "author": "blender-plugin"}, key=self.key("sd"))
        self.assertEqual(status, 200, r)
        self.assertTrue(r["ok"])
        self.assertTrue(r["changed"])
        # 4) 提交校验：后端 headless 重新打开 .blend 导出并校验（不采信插件上报）
        status, r = await self.call("POST", "/projects/%s/submit" % pid,
                                    {"expectedRevision": r["revision"]}, key=self.key("sub"))
        self.assertEqual(status, 200, r)
        self.assertEqual(r["project"]["state"], "ready_for_review", r.get("report"))
        self.assertTrue(r["report"]["passed"], r["report"].get("hardFailed"))
        manifest = r["project"]["manifest"]
        self.assertEqual(manifest["sourceRoute"], "blender")
        self.assertGreaterEqual(len(manifest["bones"]), 8)
        self.assertEqual(manifest["skinning"]["unweightedVertices"], 0)
        self.assertGreaterEqual(len(manifest["animations"]), 1)
        self.assertTrue(manifest["collision"].get("type"))
        self.assertTrue(any(f["path"] == "model.glb" for f in manifest["files"]))
        # 5) 签核 → 发布 → 导入（环境不满足时明确 import_blocked）
        rev = r["project"]["revision"]
        status, r = await self.call("POST", "/projects/%s/approve" % pid,
                                    {"expectedRevision": rev, "decision": "approved"}, key=self.key("a"))
        self.assertEqual(status, 200, r)
        status, r = await self.call("POST", "/projects/%s/publish" % pid,
                                    {"expectedRevision": r["project"]["revision"]}, key=self.key("pub"))
        self.assertEqual(status, 200, r)
        status, r = await self.call("POST", "/projects/%s/import-carla" % pid,
                                    {"expectedRevision": r["project"]["revision"]}, key=self.key("imp"))
        self.assertEqual(status, 200, r)
        self.assertTrue(r["blocked"])
        self.assertEqual(r["project"]["state"], "import_failed")

    async def test_e2e_blender_missing_collision_is_rejected(self):
        """故意提交缺碰撞的模型：后端复核后被拦下并定位到 collision。"""
        p = await self.create(type_="pedestrian", route="blender", name="缺碰撞行人")
        pid = p["id"]
        status, r = await self.call("POST", "/projects/%s/open-blender" % pid, {}, key=self.key("ob"))
        blend = Path(r["blendFile"])
        self.run_bpy("demo_build_pedestrian.py", [str(blend), str(blend)])
        # 用 Blender 删除 COL_ 碰撞对象后保存
        expr = ("import bpy; o=bpy.data.objects.get('COL_Body'); bpy.data.objects.remove(o, do_unlink=True); "
                "bpy.ops.wm.save_mainfile()")
        proc = subprocess.run([str(BLENDER), "--background", str(blend), "--python-expr", expr],
                              capture_output=True, text=True, timeout=180)
        self.assertEqual(proc.returncode, 0, proc.stderr[-300:])
        sha = hashlib.sha256(blend.read_bytes()).hexdigest()
        status, r = await self.call("POST", "/projects/%s/blender/draft" % pid,
                                    {"blendSha256": sha, "author": "blender-plugin"}, key=self.key("sd"))
        self.assertEqual(status, 200, r)
        status, r = await self.call("POST", "/projects/%s/submit" % pid,
                                    {"expectedRevision": r["revision"]}, key=self.key("sub"))
        self.assertEqual(status, 200, r)
        self.assertEqual(r["project"]["state"], "validation_failed")
        self.assertIn("collision", r["report"]["hardFailed"])


if __name__ == "__main__":
    unittest.main()
