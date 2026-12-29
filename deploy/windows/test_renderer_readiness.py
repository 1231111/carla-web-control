"""Read-only rendering reuse admission; no process is ever stopped by these tests."""
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from deploy.windows import renderer_readiness as renderer
from deploy.windows.launcher_runtime import ProcessIdentity, _windows_argv


class RendererReadinessTests(unittest.TestCase):
    def setUp(self):
        self.package = Path('C:/CARLA fixture').resolve()
        self.image = self.package / 'CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe'
        self.identity = ProcessIdentity(21516, 134000000000000000)
        self.row = {'ProcessId': self.identity.pid, 'born': self.identity.created,
                    'ExecutablePath': str(self.image),
                    'CommandLine': '"' + str(self.image) + '" -RenderOffScreen -quality-level=Medium'}

    def check(self, *, owners=None, identities=None, row=None):
        with patch.object(renderer.runtime, 'port_owners', side_effect=owners or [{21516}, {21516}]), \
             patch.object(renderer, '_installation_identity', side_effect=identities or [self.identity, self.identity]), \
             patch.object(renderer, '_process_metadata', return_value=self.row if row is None else row):
            return renderer.verify_renderer(self.package, '1.0')

    def test_recognized_medium_offscreen_is_reusable_without_claiming_rendered_frames(self):
        result = self.check()
        self.assertEqual('renderer-reuse-admitted', result['status'])
        self.assertEqual(21516, result['pid'])
        self.assertFalse(result['rendererVerified']); self.assertFalse(result['productionAccepted'])

    def test_no_engine_is_allowed_only_when_listener_remains_absent(self):
        with patch.object(renderer.runtime, 'port_owners', side_effect=[set(), set()]), \
             patch.object(renderer, '_process_metadata') as read:
            self.assertEqual('no-engine-listener', renderer.verify_renderer(self.package, '1.0')['status'])
            read.assert_not_called()
        with self.assertRaises(RuntimeError): self.check(owners=[set(), {21516}])

    def test_nullrhi_is_a_case_insensitive_independent_windows_argument(self):
        for flag in ('-NullRHI', '"-nUlLrHi"'):
            with self.subTest(flag=flag), self.assertRaisesRegex(RuntimeError, 'NullRHI'):
                self.check(row={**self.row, 'CommandLine': self.row['CommandLine'] + ' ' + flag})
        for value in ('-log=NullRHI.log', '-label="using -NullRHI text"', '-NullRHI=false'):
            with self.subTest(value=value):
                self.assertEqual('renderer-reuse-admitted', self.check(row={**self.row,
                    'CommandLine': self.row['CommandLine'] + ' ' + value})['status'])

    def test_missing_or_inconsistent_metadata_is_not_renderer_readiness(self):
        for patch_value in ({'CommandLine': None}, {'born': self.identity.created + 1},
                            {'ProcessId': 9}, {'ExecutablePath': 'C:/Other/CarlaUnreal.exe'}):
            with self.subTest(value=patch_value), self.assertRaises(RuntimeError):
                self.check(row={**self.row, **patch_value})

    def test_listener_and_process_creation_races_fail_without_a_stop_action(self):
        for owners in ([{21516}, {9}], [{21516}, set()], [{21516, 9}, {21516, 9}]):
            with self.subTest(owners=owners), self.assertRaises(RuntimeError): self.check(owners=owners)
        with self.assertRaises(RuntimeError):
            self.check(identities=[self.identity, ProcessIdentity(21516, self.identity.created + 1)])

    def test_bat_checks_before_application_stops_and_before_rpc_ready_probe(self):
        source = (Path(__file__).resolve().parents[2] / 'start_all.bat').read_text(encoding='utf-8-sig')
        normal = source[source.index(':locked\n'):source.index(':carla\n')]
        self.assertLess(normal.index('call :renderer_guard'), normal.index('call :stop_port 5173'))
        probe = source[source.index(':probe_carla\n'):source.index(':probe_gateway\n')]
        self.assertLess(probe.index('call :renderer_guard'), probe.index('g.probe_native'))
