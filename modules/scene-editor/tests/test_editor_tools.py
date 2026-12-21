"""Package boundaries, integrity checks, and rollback without live services."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("editor", root / "tools/editor.py")
editor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(editor)


class EditorToolTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.temp = Path(directory.name).resolve()
        self.module = self.temp / "editor"
        # Use the pinned vendor and lock, with tiny fixtures for the assets.
        for name in set(editor.COMMON + editor.SOURCE + editor.RUNTIME + (
            "web/dist/assets/index.css", "web/dist/assets/index.js", "web/public/models/suv/LICENSE",
            "web/dist/models/suv/LICENSE", "web/node_modules/hidden.js", "web/dist-isolated/index.html",
            "web/.env", "api/.env", "api/app/__pycache__/hidden.pyc", "api/app/credentials.key",
            "tools/roadgen/node_modules/foreign/example.py", "tools/roadgen/local.json",
            "tools/roadgen/wheel/untrusted.whl", "tools/roadgen/unknown.py",
        )):
            target = self.module / name
            target.parent.mkdir(parents=True, exist_ok=True)
            data = (root / name).read_bytes() if name.startswith("vendor/") or name.endswith("package-lock.json") else b"fixture"
            target.write_bytes(data)
        active = patch.multiple(editor, ROOT=self.module, API=self.module / "api", WEB=self.module / "web")
        active.start()
        self.addCleanup(active.stop)

    def package(self, kind, filename):
        path = self.temp / filename
        editor.package(argparse.Namespace(kind=kind, output=path))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        editor.verify_archive(path, digest)
        with zipfile.ZipFile(path) as package:
            self.assertEqual(
                {name for name in package.namelist() if name.startswith("tools/roadgen/")},
                {"tools/roadgen/" + name for name in (
                    "generate.py", "install.py", "package.json", "package-lock.json",
                    "runner.cjs", "upstream-lock.json")},
            )
        return path, digest

    def test_source_reproducible_and_self_contained(self):
        path, digest = self.package("source", "one.zip")
        self.assertEqual(digest, self.package("source", "two.zip")[1])
        with zipfile.ZipFile(path) as package:
            self.assertIn("web/public/models/suv/LICENSE", package.namelist())
            self.assertIn("web/package-lock.json", package.namelist())
            self.assertFalse(any(any(word in name for word in (
                "node_modules", ".env", "__pycache__", "web/dist", ".key",
            )) for name in package.namelist()))
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            editor.verify_archive(path, "0" * 64)

    def test_runtime_extract_and_rollback(self):
        archive, digest = self.package("runtime", "runtime.zip")
        state = self.temp / "state"
        for label in ("old", "new"):
            release = self.temp / label
            args = argparse.Namespace(archive=archive, sha256=digest, destination=release)
            editor.extract(args)
            with self.assertRaisesRegex(ValueError, "already exists"):
                editor.extract(args)
            self.assertTrue((release / "web/dist/index.html").is_file())
            self.assertTrue((release / "web/dist/assets/index.js").is_file())
            self.assertTrue((release / "web/dist/models/suv/LICENSE").is_file())
            self.assertFalse((release / "web/src").exists())
            editor.select_release(argparse.Namespace(command="activate", state=state, release=release))
        rollback = argparse.Namespace(command="rollback", state=state)
        editor.select_release(rollback)
        pointer = state / "active.json"
        original = pointer.read_bytes()
        self.assertEqual(json.loads(original)["current"], str(self.temp / "old"))
        (self.temp / "new/web/dist/index.html").write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "file mismatch"):
            editor.select_release(rollback)
        self.assertEqual(original, pointer.read_bytes())

    def test_rejects_invalid_release_paths(self):
        for name in ("../escape", "C:/escape", "//server/escape", "dir\\escape", "name:stream", "NUL.txt"):
            manifest = {"format": editor.FORMAT, "kind": "source", "files": [{"path": name}]}
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Invalid or duplicate"):
                editor.parse_manifest(json.dumps(manifest))

    def test_rejects_vendor_changes(self):
        (self.module / editor.FOUNDATION).write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "Foundation checksum mismatch"):
            self.package("source", "bad.zip")


if __name__ == "__main__":
    unittest.main()
