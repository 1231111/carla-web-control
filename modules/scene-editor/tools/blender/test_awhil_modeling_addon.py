"""Addon upload contract tests with a bpy stub (no Blender needed).

Run: python3 -m unittest tools/blender/test_awhil_modeling_addon.py
"""
import hashlib, importlib.util, io, json, os, sys, tempfile, types, unittest
import urllib.error
from unittest import mock

BLEND = b"BLENDER-v402\x00fake-blend-bytes"
SHA = hashlib.sha256(BLEND).hexdigest()


def load_addon(blend_path):
    bpy = types.ModuleType("bpy")
    bpy.types = types.SimpleNamespace(Operator=object, Panel=object)
    bpy.data = types.SimpleNamespace(filepath=blend_path)
    bpy.ops = types.SimpleNamespace(wm=types.SimpleNamespace(save_mainfile=lambda: None))
    bpy.utils = types.SimpleNamespace(register_class=lambda cls: None,
                                      unregister_class=lambda cls: None)
    sys.modules["bpy"] = bpy
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "awhil_modeling_addon.py")
    spec = importlib.util.spec_from_file_location("awhil_modeling_addon", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeResponse:
    def __init__(self, payload, status=200):
        self.status, self._raw = status, json.dumps(payload).encode()
    def read(self):
        return self._raw
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        return False


class Operator:
    reports = None
    def report(self, level, message):
        self.reports.append((level, message))


class AddonUploadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".blend", delete=False)
        tmp.write(BLEND); tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        self.addon = load_addon(tmp.name)
        self.context = types.SimpleNamespace(scene={})
        env = {"AWHIL_MODELING_API": "http://platform:8010/", "AWHIL_MODELING_DRAFT": "draft-1",
               "AWHIL_MODELING_USER": "alice", "AWHIL_MODELING_TOKEN": "secret-token",
               "AWHIL_MODELING_REVISION": "7"}
        patcher = mock.patch.dict(os.environ, env, clear=False)
        patcher.start(); self.addCleanup(patcher.stop)
        self.requests = []

    def run_operator(self, cls, urlopen):
        operator = cls.__new__(cls)
        operator.reports = []
        operator.report = lambda level, message: operator.reports.append((level, message))
        with mock.patch("urllib.request.urlopen", urlopen):
            result = cls.execute(operator, self.context)
        return result, operator.reports

    def test_save_uploads_blend_with_contract_headers(self):
        def urlopen(request, timeout=None):
            self.requests.append(request)
            return FakeResponse({"code": 0, "data": {"revision": 8, "sourceSha256": SHA}})
        result, reports = self.run_operator(self.addon.AWHIL_OT_save, urlopen)
        self.assertEqual(result, {'FINISHED'})
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual(request.get_method(), "PUT")
        self.assertEqual(request.full_url,
                         "http://platform:8010/api/v1/scene-editor/modeling/drafts/draft-1/source-blend")
        self.assertEqual(request.data, BLEND)
        headers = {key.lower(): value for key, value in request.header_items()}
        self.assertEqual(headers["x-aw-user"], "alice")
        self.assertEqual(headers["x-asset-sha256"], SHA)
        self.assertEqual(headers["x-expected-revision"], "7")
        self.assertEqual(headers["authorization"], "Bearer secret-token")
        self.assertEqual(os.environ["AWHIL_MODELING_REVISION"], "8")
        self.assertEqual(self.context.scene["awhil_uploaded_sha256"], SHA)
        self.assertIn("已保存并上传", reports[0][1])

    def test_submit_uploads_before_submit(self):
        def urlopen(request, timeout=None):
            self.requests.append(request)
            if request.get_method() == "PUT":
                return FakeResponse({"code": 0, "data": {"revision": 8, "sourceSha256": SHA}})
            return FakeResponse({"code": 0, "data": {"status": "ready_for_review", "revision": 9}})
        result, _reports = self.run_operator(self.addon.AWHIL_OT_submit, urlopen)
        self.assertEqual(result, {'FINISHED'})
        self.assertEqual([r.get_method() for r in self.requests], ["PUT", "POST"])
        self.assertTrue(self.requests[1].full_url.endswith("/drafts/draft-1/submit"))
        headers = {key.lower(): value for key, value in self.requests[1].header_items()}
        self.assertEqual(headers["x-aw-user"], "alice")
        self.assertIn("idempotency-key", headers)

    def test_upload_failure_never_submits_or_fakes_success(self):
        def urlopen(request, timeout=None):
            self.requests.append(request)
            raise urllib.error.HTTPError(request.full_url, 409, "conflict", {},
                                         io.BytesIO(json.dumps(
                                             {"code": 409, "message": "修订冲突"}).encode()))
        result, reports = self.run_operator(self.addon.AWHIL_OT_submit, urlopen)
        self.assertEqual(result, {'CANCELLED'})
        self.assertEqual([r.get_method() for r in self.requests], ["PUT"])
        self.assertEqual(reports[0][0], {'ERROR'})
        self.assertIn("409", reports[0][1])
        self.assertIn("修订冲突", reports[0][1])

    def test_missing_platform_config_is_explicit_failure(self):
        with mock.patch.dict(os.environ, {"AWHIL_MODELING_API": "", "AWHIL_MODELING_DRAFT": ""}):
            result, reports = self.run_operator(
                self.addon.AWHIL_OT_save, lambda *a, **k: self.fail("must not upload"))
        self.assertEqual(result, {'CANCELLED'})
        self.assertIn("未上传", reports[0][1])

    def test_no_token_or_revision_headers_when_unset(self):
        def urlopen(request, timeout=None):
            self.requests.append(request)
            return FakeResponse({"code": 0, "data": {}})
        with mock.patch.dict(os.environ, {"AWHIL_MODELING_TOKEN": "", "AWHIL_MODELING_REVISION": ""}):
            result, _reports = self.run_operator(self.addon.AWHIL_OT_save, urlopen)
        self.assertEqual(result, {'FINISHED'})
        headers = {key.lower() for key, _value in self.requests[0].header_items()}
        self.assertNotIn("authorization", headers)
        self.assertNotIn("x-aw-token", headers)
        self.assertNotIn("x-expected-revision", headers)
        self.assertIn("x-asset-sha256", headers)


if __name__ == "__main__":
    unittest.main()
