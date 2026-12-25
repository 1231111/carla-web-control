from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import scene_editor_service as editor

PAGE = '<script type="module" src="/assets/app.js"></script><link rel="stylesheet" href="/assets/app.css">'


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "workspace"
        self.state = Path(self.temporary.name) / "state"
        self.module = self.root / "modules/scene-editor/services/scene-editor-service"
        for filename in ("web/package.json", "web/package-lock.json", "api/requirements.txt",
                         "api/requirements.lock", "api/requirements-dev.lock", "tools/editor.py",
                         "vendor/foundation.tgz", "web/src/main.ts", "web/public/model.glb",
                         "web/vite.config.ts", "web/dist/index.html", "web/dist/assets/app.js",
                         "web/dist/assets/app.css"):
            path = self.module / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(PAGE + "<!--old-->" if filename.endswith("index.html") else filename, encoding="utf-8")
        self.python = self.root / ".venv312/Scripts/python.exe"

    def build(self, command, **kwargs):
        if command[-1] == "build":
            (self.module / "web/dist/index.html").write_text(PAGE + "<!--new-->", encoding="utf-8")
            for name in ("app.js", "app.css"):
                (self.module / "web/dist/assets" / name).write_text("built", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0)

    def prepare(self, **kwargs):
        return editor.prepare(self.root, self.python, self.state, **kwargs)

    def test_spec_keeps_own_interpreter_and_static_boundary(self):
        argv, cwd, env = editor.scene_editor_spec(self.root)
        self.assertEqual(Path(argv[0]), self.module / ".venv/Scripts/python.exe")
        self.assertEqual(argv[1:], ["-I", "-B", "-m", "uvicorn", "app.site:app", "--app-dir", ".",
                                   "--host", "127.0.0.1", "--port", "8010", "--workers", "1"])
        self.assertEqual(cwd, self.module / "api")
        self.assertEqual(env, {"PLATFORM_API_URL": editor.platform.MANAGEMENT,
                              "SCENE_EDITOR_STATIC_DIR": str(self.module / "web/dist")})

    def test_only_marked_source_checkout_may_reuse_its_previous_virtualenv(self):
        legacy = self.root / "modules/scene-editor/.venv/Scripts/python.exe"
        legacy.parent.mkdir(parents=True)
        legacy.touch()
        self.assertEqual(editor._interpreter(self.module), self.module / ".venv/Scripts/python.exe")
        (self.module / ".source-checkout").touch()
        self.assertEqual(editor._interpreter(self.module), legacy)
        own = self.module / ".venv/Scripts/python.exe"
        own.parent.mkdir(parents=True)
        own.touch()
        self.assertEqual(editor._interpreter(self.module), own)

    def test_existing_dependencies_build_once_then_reuse_without_install(self):
        with patch.object(editor, "_dependencies_ready", return_value=True), \
                patch.object(editor.subprocess, "run", side_effect=self.build) as run:
            self.assertTrue(self.prepare())
            self.assertFalse(self.prepare())
        self.assertEqual([call.args[0][-1] for call in run.call_args_list], ["build"])
        backups = list((self.state / "scene-editor-backups").glob("*/dist/index.html"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), PAGE + "<!--old-->")

    def test_content_changes_force_build_even_when_timestamp_is_unchanged(self):
        with patch.object(editor, "_dependencies_ready", return_value=True), \
                patch.object(editor.subprocess, "run", side_effect=self.build) as run:
            self.prepare()
            source = self.module / "web/src/main.ts"
            stamp = source.stat()
            source.write_text("edited", encoding="utf-8")
            import os
            os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            self.assertTrue(self.prepare())
            (self.module / "api/app").mkdir()
            (self.module / "api/app/main.py").write_text("changed backend", encoding="utf-8")
            self.assertFalse(self.prepare())
            self.assertTrue(self.prepare(rebuild=True))
        self.assertEqual(run.call_count, 3)

    def test_missing_dist_rebuilds_and_tracked_lock_changes_install(self):
        with patch.object(editor, "_dependencies_ready", return_value=True), \
                patch.object(editor.subprocess, "run", side_effect=self.build) as run:
            self.prepare()
            (self.module / "web/dist/index.html").unlink()
            self.assertTrue(self.prepare())
            (self.module / "web/package-lock.json").write_text("new lock", encoding="utf-8")
            self.assertTrue(self.prepare())
        self.assertEqual([call.args[0][-2:] for call in run.call_args_list][-2], ["install", "--dev"])
        self.assertEqual(run.call_count, 4)

    def test_missing_dependencies_install_then_verify(self):
        with patch.object(editor, "_dependencies_ready", side_effect=[False, True]), \
                patch.object(editor.subprocess, "run", side_effect=self.build) as run:
            self.assertTrue(self.prepare())
        self.assertEqual(run.call_args_list[0].args[0][-2:], ["install", "--dev"])
        self.assertEqual(run.call_args_list[1].args[0][-1], "build")
        self.assertTrue(all(call.kwargs["timeout"] == 1800 for call in run.call_args_list))

    def test_missing_referenced_javascript_or_stylesheet_rebuilds(self):
        with patch.object(editor, "_dependencies_ready", return_value=True), \
                patch.object(editor.subprocess, "run", side_effect=self.build) as run:
            self.prepare()
            for name in ("app.js", "app.css"):
                (self.module / "web/dist/assets" / name).unlink()
                self.assertTrue(self.prepare())
                self.assertTrue((self.module / "web/dist/assets" / name).is_file())
            self.assertFalse(self.prepare())
        self.assertEqual(run.call_count, 3)

    def test_build_with_missing_referenced_asset_never_records_success(self):
        def incomplete(command, **kwargs):
            (self.module / "web/dist/index.html").write_text(PAGE.replace("app.js", "missing.js"), encoding="utf-8")
        with patch.object(editor, "_dependencies_ready", return_value=True), \
                patch.object(editor.subprocess, "run", side_effect=incomplete):
            with self.assertRaisesRegex(RuntimeError, "complete web/dist"):
                self.prepare()
        self.assertFalse(list(self.state.glob("scene-editor-*.json")))
        self.assertEqual((self.module / "web/dist/index.html").read_text(encoding="utf-8"), PAGE + "<!--old-->")

    def test_failed_build_restores_existing_static_release_and_keeps_marker(self):
        with patch.object(editor, "_dependencies_ready", return_value=True), \
                patch.object(editor.subprocess, "run", side_effect=self.build):
            self.prepare()
        marker = next(self.state.glob("scene-editor-*.json"))
        original = marker.read_bytes()
        (self.module / "web/src/main.ts").write_text("broken", encoding="utf-8")
        def fail(command, **kwargs):
            (self.module / "web/dist/index.html").write_text("partial", encoding="utf-8")
            raise subprocess.CalledProcessError(1, command)
        with patch.object(editor, "_dependencies_ready", return_value=True), \
                patch.object(editor.subprocess, "run", side_effect=fail):
            with self.assertRaises(subprocess.CalledProcessError):
                self.prepare()
        self.assertEqual((self.module / "web/dist/index.html").read_text(encoding="utf-8"), PAGE + "<!--new-->")
        self.assertEqual(marker.read_bytes(), original)
        self.assertEqual(len(list((self.state / "scene-editor-backups").glob("*/dist/index.html"))), 2)

    def test_workspace_markers_do_not_collide(self):
        other = self.root.with_name("other")
        import shutil
        shutil.copytree(self.root, other)
        with patch.object(editor, "_dependencies_ready", return_value=True), \
                patch.object(editor.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
            self.prepare()
            self.assertTrue(editor.prepare(other, self.python, self.state))
        self.assertEqual(len(list(self.state.glob("scene-editor-*.json"))), 2)

    def test_dependencies_are_actually_probed_without_importing_application(self):
        (self.module / ".venv/Scripts").mkdir(parents=True)
        (self.module / ".venv/Scripts/python.exe").touch()
        with patch.object(editor.shutil, "which", return_value="node.exe"), \
                patch.object(editor.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            self.assertTrue(editor._dependencies_ready(self.module))
        self.assertIn("import fastapi, uvicorn, httpx, pydantic", run.call_args_list[0].args[0])
        self.assertIn("require.resolve", run.call_args_list[1].args[0][-1])
        self.assertFalse(any("app.main" in str(call) for call in run.call_args_list))


class ReadinessTests(unittest.TestCase):
    def responses(self, origin, path, **kwargs):
        self.assertEqual(origin, editor.SCENE_EDITOR)
        self.assertNotIn("body", kwargs)
        return {"/health": {"status": "ok", "contract": editor.CONTRACT,
                            "upstream": editor.platform.MANAGEMENT},
                "/api/v1/scene-editor/contract": {"contract": editor.CONTRACT, "scenarioSource": "platform-api"},
                "/compose": self.page,
                "/assets/app.js": "console.log('editor')",
                "/assets/app.css": ".editor{}"}.get(path)

    def setUp(self):
        self.page = PAGE

    def test_real_contract_static_page_and_both_resources_are_required(self):
        with patch.object(editor.platform, "_request", side_effect=self.responses) as request:
            self.assertTrue(editor.ready())
        self.assertEqual(request.call_count, 5)
        self.assertTrue(request.call_args.kwargs["text"])
        self.assertEqual(request.call_args.kwargs["limit"], 4 * 1024 * 1024)

    def test_wrong_service_or_missing_static_resources_never_ready(self):
        for missing in ("/health", "/api/v1/scene-editor/contract", "/assets/app.js", "/assets/app.css"):
            with self.subTest(missing=missing), patch.object(editor.platform, "_request",
                    side_effect=lambda origin, path, **kw: None if path == missing else self.responses(origin, path, **kw)):
                self.assertFalse(editor.ready())

    def test_external_assets_and_incomplete_pages_fail_without_remote_fetch(self):
        for page in ('<html>other service</html>', self.page.replace('/assets/app.js', 'https://external.invalid/app.js'),
                     self.page.replace('/assets/app.css', '/api/private.css')):
            with self.subTest(page=page), patch.object(editor.platform, "_request", side_effect=self.responses) as request:
                self.page = page
                self.assertFalse(editor.ready())
                self.assertTrue(all(call.args[0] == editor.SCENE_EDITOR for call in request.call_args_list))

    def test_running_release_must_match_workspace_entry_resources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            index = root / "modules/scene-editor/services/scene-editor-service/web/dist/index.html"
            index.parent.mkdir(parents=True)
            with patch.object(editor.platform, "_request", side_effect=self.responses):
                self.assertFalse(editor.ready(root=root))
                index.write_text(self.page, encoding="utf-8")
                self.assertTrue(editor.ready(root=root))
                index.write_text(self.page.replace("app.js", "different.js"), encoding="utf-8")
                self.assertFalse(editor.ready(root=root))


if __name__ == "__main__":
    unittest.main()
