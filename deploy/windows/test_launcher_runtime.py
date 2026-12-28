import concurrent.futures
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import launcher_runtime as rt


class LocalHTTPTests(unittest.TestCase):
    def test_only_read_json_from_local_endpoint_and_never_follow_redirect(self):
        observed = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                observed.append((self.path, self.headers.get("X-Test")))
                self.send_response({"/redirect": 302, "/disabled": 503}.get(self.path, 200))
                if self.path == "/redirect":
                    self.send_header("Location", "/must-not-follow")
                self.end_headers()
                self.wfile.write({"/array": b"[]", "/disabled": b'{"code":"execution_disabled"}'}.get(self.path, b'{"ok":true}'))

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                self.assertEqual(rt.get_json(url + "/health", headers={"X-Test": "local"}), {"ok": True})
                with self.assertRaises(HTTPError):
                    rt.get_json(url + "/redirect", headers={"X-Test": "local"})
                with self.assertRaises(ValueError):
                    rt.get_json(url + "/array")
                with self.assertRaises(HTTPError) as disabled:
                    rt.get_json(url + "/disabled")
                self.assertEqual(disabled.exception.read(), b'{"code":"execution_disabled"}')
                with self.assertRaises(ValueError):
                    rt.get_json("http://example.com")
                self.assertEqual(observed, [("/health", "local"), ("/redirect", "local"),
                                            ("/array", None), ("/disabled", None)])
            finally:
                server.shutdown()
                thread.join(2)


@unittest.skipUnless(os.name == "nt", "Windows startup process and file semantics")
class WindowsRuntimeTests(unittest.TestCase):
    def test_overlapping_launches_locked_until_handle_closes(self):
        with TemporaryDirectory() as directory:
            with rt.startup_lock(directory):
                with self.assertRaises(RuntimeError), rt.startup_lock(directory):
                    self.fail("overlapping launcher acquired lock")
            with rt.startup_lock(directory):
                pass

    def test_execution_key_published_once_across_races_bad_keys_are_never_reset(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ):
            os.environ.pop("AW_HIL_CARLA_EXECUTION_KEY", None)
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                keys = list(pool.map(rt.execution_key, [tmp] * 12))
            self.assertEqual(len(set(keys)), 1)
            self.assertGreaterEqual(len(keys[0]), 32)
            os.environ["AW_HIL_CARLA_EXECUTION_KEY"] = "x" * 64
            with self.assertRaisesRegex(ValueError, "differ"):
                rt.execution_key(tmp)
            path = Path(tmp, "execution-key.txt")
            self.assertEqual(path.read_text(), keys[0])
            path.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                rt.execution_key(tmp)
            self.assertEqual(path.read_bytes(), b"bad")

    def test_key_reader_shares_delete_access_during_atomic_publication(self):
        import ctypes
        from ctypes import wintypes
        with TemporaryDirectory() as tmp, patch.dict(os.environ):
            os.environ.pop("AW_HIL_CARLA_EXECUTION_KEY", None)
            key = rt.execution_key(tmp)
            path = str(Path(tmp, "execution-key.txt"))
            # Keep the same access as MoveFile's publishing handle to reproduce
            # the brief post-rename interval deterministically on every run.
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            open_file = kernel.CreateFileW
            open_file.restype = wintypes.HANDLE
            handle = open_file(wintypes.LPCWSTR(path), 0x00010000, 0x7, None, 3, 0x80, None)
            self.assertNotEqual(handle, wintypes.HANDLE(-1).value)
            try:
                self.assertEqual(rt.execution_key(tmp), key)
            finally:
                kernel.CloseHandle(wintypes.HANDLE(handle))

    def test_listener_and_nonlistener_distinction(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            self.assertFalse(rt.port_owners(port))
            sock.listen(1)
            self.assertIn(os.getpid(), rt.port_owners(port))

    def test_cloud_module_entry_is_recognized(self):
        with TemporaryDirectory(prefix="aw hil cloud ") as directory:
            root = Path(directory)
            command = '"python" -m aw_cloud_control.cluster_api'
            self.assertFalse(rt._is_gateway({"CommandLine": command}, root))
            (root / "aw_cloud_control").mkdir()
            (root / "aw_cloud_control" / "cluster_api.py").write_text("", encoding="utf8")
            self.assertTrue(rt._is_gateway({"CommandLine": command}, root))
            self.assertFalse(rt._is_gateway({"CommandLine": '"python" -m other.module'}, root))

    def test_spawn_with_spaces_owned_identity_rechecked_before_stop(self):
        with TemporaryDirectory(prefix="aw hil launcher ") as directory:
            root = Path(directory)
            entry = root / "main.py"
            # If a test fails, the fixture also has a bounded lifetime.
            entry.write_text(
                "from pathlib import Path\nimport os, time\n"
                "print('service output', flush=True)\nPath('ready').write_text(str(os.getpid()))\n"
                "for _ in range(300):\n"
                "    if Path('finish').exists(): break\n"
                "    time.sleep(0.05)\n",
                encoding="utf8",
            )
            isolated = root / "client env"
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(isolated)], check=True)
            interpreter = isolated / "Scripts/python.exe"
            env = dict(os.environ)
            process = rt.spawn_service("fixture", [str(interpreter), "-u", str(entry)], root, env, root / "logs")
            try:
                until = time.monotonic() + 5
                while not (root / "ready").exists() and time.monotonic() < until and process.poll() is None:
                    time.sleep(.02)
                pid = int((root / "ready").read_text())
                identity = rt.gateway_process(pid, root, interpreter)
                self.assertIsNotNone(identity)
                self.assertEqual(identity.pid, pid)
                alt = root / "other"
                alt.mkdir()
                (alt / "main.py").touch()
                self.assertIsNone(rt.gateway_process(pid, alt, interpreter))
                with self.assertRaises(RuntimeError):
                    rt.stop_gateway(replace(identity, created=identity.created - 1), lambda: True)
                with self.assertRaises(RuntimeError):
                    rt.stop_gateway(identity, lambda: False)
                self.assertIsNone(process.poll())
                rt.stop_gateway(identity, lambda: True)
                process.wait(timeout=5)
                self.assertIn("service output", (root / "logs/fixture.log").read_text())
            finally:
                (root / "finish").touch()
                process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
