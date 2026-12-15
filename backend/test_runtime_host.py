"""Unified process boundary. All clients and worlds are local fixtures."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import secrets
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

from fastapi import FastAPI

from backend.fleet_gateway import RuntimeHost
from backend.application.runtime.mutation_gate import MutationDenied, MutationGate


class RuntimeHostTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.env = {"AW_HIL_ENABLE_FLEET": "1", "AW_CLOUD_MODE": "isolated",
                    "AW_HIL_FLEET_KEY": secrets.token_hex(24), "AISTAR_DATA_DIR": str(self.root / "runtime"),
                    "AW_HIL_FLEET_ARCHIVE_DIR": str(self.root / "runs")}
        self.gate = MutationGate(lambda: "session")
        self.id = str(uuid4())
        self.carla = NS(Client=Mock())
        self.app = FastAPI()

    def host(self, rpc=32611, *, host="127.0.0.1", auto=False, **env):
        instance = RuntimeHost(self.app, self.carla, self.gate, self.id, host, rpc, auto, auto,
                               env={**self.env, **env})
        self.addCleanup(instance.close)
        return instance

    def test_same_host_same_authority_no_native_io_before_start(self):
        instance = self.host()
        self.assertIs(self.gate, instance.fleet.gate)
        self.assertEqual(self.id, instance.fleet.gateway_id)
        self.carla.Client.assert_not_called()
        self.assertIn("/api/engine/fleet/readiness", self.app.openapi()["paths"])
        ticket = self.gate.claim("single-run")
        with self.assertRaises(ValueError):
            instance.fleet.ready()
        with self.assertRaises(MutationDenied):
            instance.fleet.gate.claim("fleet-run")
        self.gate.release(ticket)
        ticket = instance.fleet.gate.claim("fleet-run")
        with self.assertRaises(MutationDenied):
            self.gate.reserve()
        with self.assertRaises(MutationDenied):
            self.gate.claim("single-run")
        self.gate.release(ticket)

    def test_workstation_never_enables_fleet_implicitly(self):
        self.assertIsNone(self.host(2000, AW_HIL_ENABLE_FLEET="0").fleet)
        for overrides in ({"rpc": 2000}, {"auto": True}, {"host": "localhost"}, {"AW_CLOUD_MODE": "production"},
                          {"AW_HIL_CARLA_EXECUTION_KEY": self.env["AW_HIL_FLEET_KEY"]},
                          {"AW_CLOUD_V1_KEY": self.env["AW_HIL_FLEET_KEY"]},
                          {"AISTAR_RESUME_SESSION_FILE": "session"}, {"AISTAR_DATA_DIR": ""},
                          {"AW_HIL_FLEET_ARCHIVE_DIR": ""}):
            with self.subTest(overrides=tuple(overrides)), self.assertRaises(ValueError):
                self.host(**overrides)
        self.carla.Client.assert_not_called()
        self.assertFalse(any("/fleet/" in path for path in self.app.openapi()["paths"]))

    def test_local_rpc_port_reserved_for_lifetime_even_when_fleet_off(self):
        # Let the OS choose a free UDP port, never use the workstation address.
        first = self.host(0, AW_HIL_ENABLE_FLEET="0")
        first.open()
        second = self.host(first.owner.getsockname()[1], AW_HIL_ENABLE_FLEET="0")
        with self.assertRaises(OSError):
            second.open()
        first.close()
        second.open()
        self.assertIsNotNone(second.owner)
        self.carla.Client.assert_not_called()

    def test_unsealed_previous_execution_fences_all_writers_after_restart(self):
        (self.root / "runs" / str(uuid4())).mkdir(parents=True)
        self.assertTrue(self.host().fleet.blocked)
        with self.assertRaises(MutationDenied):
            self.gate.claim("single-run")
        with self.assertRaises(MutationDenied):
            self.gate.reserve()
