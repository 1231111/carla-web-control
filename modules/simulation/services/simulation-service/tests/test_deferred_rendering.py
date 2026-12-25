"""Offline checks for the optional isolated OpenDRIVE rendering experiment."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


def world(identity, *, synchronous=False, no_rendering=False):
    instance = Mock(id=identity)
    instance.get_settings.return_value = SimpleNamespace(synchronous_mode=synchronous, no_rendering_mode=no_rendering)
    return instance


class DeferredRenderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "tools"), *sys.path]):
            import verify_opendrive_world
        cls.verifier = verify_opendrive_world
        cls.cli = ["verify", "--carla-root", "unused"]
        cls.rendered = ["--managed", "--verify-gateway-spawn", "--rendered"]
        cls.ports = (24860, 24861, 24862)

    def test_invalid_options_are_rejected_before_verification(self):
        for flags in (["--defer-rendering"], ["--managed", "--verify-gateway-spawn", "--defer-rendering"],
                      ["--rendered", "--defer-rendering"], ["--managed", "--rendered", "--defer-rendering"],
                      ["--min-free-memory-gib", "1"], ["--min-free-memory-gib", "nan"]):
            with self.subTest(flags=flags), patch.object(sys, "argv", self.cli + flags), \
                    patch.object(self.verifier, "verify") as verify, redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    self.verifier.main()
                self.assertEqual(raised.exception.code, 2)
                verify.assert_not_called()

    def test_rendering_deferral_and_memory_preflight_are_opt_in(self):
        for flags, expected in (([], False), (["--defer-rendering", "--min-free-memory-gib", "15"], True)):
            with self.subTest(flags=flags), patch.object(sys, "argv", self.cli + self.rendered + flags), \
                    patch.object(self.verifier, "verify") as verify, redirect_stdout(StringIO()):
                self.verifier.main()
                args = verify.call_args.args[0]
                self.assertIs(args.defer_rendering, expected)
                self.assertEqual(args.min_free_memory_gib, 15 if expected else None)

    def test_memory_preflight_stops_before_binds_processes_or_listener_queries(self):
        argv = self.cli + self.rendered + ["--defer-rendering", "--min-free-memory-gib", "15"]
        for available in (15 * 1024**3 - 1, OSError("memory probe failed")):
            with self.subTest(available=available), patch.object(sys, "argv", argv), \
                    patch.object(self.verifier, "available_physical_bytes", side_effect=[available]), \
                    patch.object(self.verifier, "require_available") as ports, \
                    patch.object(self.verifier, "listener_pids") as listeners, \
                    patch.object(self.verifier.subprocess, "Popen") as spawn, redirect_stdout(StringIO()) as output:
                self.assertEqual(self.verifier.main(), 1)
                report = json.loads(output.getvalue())
                self.assertEqual(report["stage"], "memory-preflight")
                self.assertIs(report["passed"], False)
                self.assertIs(report["memoryPreflight"]["passed"], False)
                self.assertIn("memory", report["error"])
                ports.assert_not_called()
                listeners.assert_not_called()
                spawn.assert_not_called()

    def test_memory_preflight_allows_exact_threshold(self):
        report = {}
        with patch.object(self.verifier, "available_physical_bytes", return_value=15 * 1024**3):
            self.verifier.check_memory_before_start(15, report)
        self.assertEqual(report["memoryPreflight"], {"passed": True, "minimumFreeGiB": 15,
                                                     "availablePhysicalBytes": 15 * 1024**3})

    def defer(self, initial, *readbacks, pid=124, exited=False):
        client, engine, report = Mock(), Mock(pid=124), {}
        engine.poll.return_value = 0 if exited else None
        client.get_world.side_effect = readbacks
        with patch.object(self.verifier, "listener_pids", return_value={p: {pid} for p in self.ports}):
            self.verifier.defer_initial_rendering(client, initial, engine, self.ports, report)
        return report

    def test_deferral_requires_live_exclusive_owner_and_initial_asynchronous_world(self):
        for observed, options in ((world(1), {"pid": 999}), (world(1), {"exited": True}),
                                  (world(2), {}), (world(1, synchronous=True), {})):
            with self.subTest(observed=observed, options=options), self.assertRaises(RuntimeError):
                self.defer(world(1), observed, **options)
            observed.apply_settings.assert_not_called()

    def test_initial_rendering_requires_fresh_settings_readback(self):
        initial, confirmed = world(1), world(1, no_rendering=True)
        report = self.defer(initial, initial, confirmed, confirmed)
        initial.apply_settings.assert_called_once()
        self.assertIs(initial.apply_settings.call_args.args[0].no_rendering_mode, True)
        self.assertEqual(report["deferredRendering"]["initial"],
                         {"worldId": "1", "noRenderingMode": True, "synchronousMode": False})
        for stale in (world(1), world(1, no_rendering=1), world(1, synchronous=True, no_rendering=True), world(2)):
            with self.subTest(stale=stale), self.assertRaises(RuntimeError):
                self.defer(world(1), world(1), stale, stale)
            stale.apply_settings.assert_not_called()

    def test_generated_map_requires_fresh_identity_and_restored_rendering_without_writes(self):
        observed, client, report = world(2), Mock(), {"deferredRendering": {}}
        client.get_world.return_value = observed
        self.verifier.check_rendering(client, 2, deferred=False, report=report)
        self.assertEqual(report["deferredRendering"]["generated"],
                         {"worldId": "2", "synchronousMode": False, "noRenderingMode": False})
        observed.apply_settings.assert_not_called()
        for stale in (world(1), world(2, synchronous=True), world(2, no_rendering=True),
                      world(2, synchronous=0), world(2, no_rendering=0), world(True)):
            client.get_world.return_value = stale
            with self.subTest(stale=stale), self.assertRaises(RuntimeError):
                self.verifier.check_rendering(client, 2, deferred=False, report=report)
            stale.apply_settings.assert_not_called()
        client.get_world.side_effect = [observed, world(3)]
        with self.assertRaises(RuntimeError):
            self.verifier.check_rendering(client, 2, deferred=False, report=report)
        observed.apply_settings.assert_not_called()

    def test_managed_verification_stops_before_ego_spawn_if_map_reused_or_rendering_not_restored(self):
        args = SimpleNamespace(carla_root=Path("unused"), defer_rendering=True, verify_gateway_spawn=True)
        ports = tuple(range(24860, 24866))
        for generated in (world(1), world(2, no_rendering=True)):
            client, report = Mock(), {"deferredRendering": {}}
            client.get_world.return_value = generated
            child = Mock(pid=124)
            owners = lambda requested: {p: {child.pid} for p in requested}
            with self.subTest(identity=generated.id), patch.object(self.verifier, "wait_http"), \
                    patch.object(self.verifier, "wait_state"), patch.object(self.verifier, "http") as http, \
                    patch.object(self.verifier, "listener_pids", side_effect=owners), \
                    patch.object(self.verifier, "management_load", return_value=generated), \
                    self.assertRaises(RuntimeError):
                self.verifier.real_platform(args, Path("unused"), "test", client, world(1), ports, report,
                                            Mock(return_value=child))
            self.assertEqual(report["stage"], "generated-rendering-readback")
            http.assert_called_once_with(ports[3], "/api/connect", {})
            generated.get_map.assert_not_called()
            generated.apply_settings.assert_not_called()


if __name__ == "__main__":
    unittest.main()
