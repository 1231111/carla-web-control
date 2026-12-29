"""The public gateway client admits bounded map reads beyond ordinary status size."""
import asyncio
import json
import os
import unittest
from unittest.mock import patch

from modules.simulation.modules.live_engine.domain.engine_gateway import EngineGatewayClient, EngineGatewayError


class NativeMapGatewayClientTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.mode, self.requests = 'large', []
        self.server = await asyncio.start_server(self.respond, '127.0.0.1', 0)
        port = self.server.sockets[0].getsockname()[1]
        self.client = EngineGatewayClient(f'http://127.0.0.1:{port}', timeout=2)
        self.environment = patch.dict(os.environ, {'AW_HIL_CARLA_EXECUTION_KEY': 'test-map-readback-key-' + 'x' * 32})
        self.environment.start()

    async def asyncTearDown(self):
        self.environment.stop(); self.server.close(); await self.server.wait_closed()

    async def respond(self, reader, writer):
        self.requests.append(await reader.readuntil(b'\r\n\r\n'))
        lane = {'roadId': '1', 'sectionId': 0, 'laneId': -1, 'laneType': 'Driving',
                'marking': {'left': ['Solid'] * 6000, 'right': ['Broken'] * 6000},
                'centerline': [[0., 0., 3.]] * 6000, 'leftEdge': [[0., 2., 3.]] * 6000,
                'rightEdge': [[0., -2., 3.]] * 6000}
        value = {'contractVersion': 'aw-hil.native-map-preview/1', 'sourceSha256': 'a' * 64,
                 'worldId': '12', 'mapName': 'Town10', 'opendriveSha256': 'b' * 64,
                 'coordinateSystem': 'ENU', 'sampleDistanceM': 2, 'lanes': [lane],
                 'engineVerified': False, 'productionAccepted': False}
        raw = json.dumps(value).encode()
        size = len(raw) if self.mode == 'large' else 16 * 1024 * 1024 + 1
        writer.write(f'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {size}\r\n\r\n'.encode())
        if self.mode == 'large': writer.write(raw)
        await writer.drain(); writer.close(); await writer.wait_closed()

    async def test_large_read_uses_exact_get_and_does_not_hit_status_response_budget(self):
        value = await self.client.native_map_geometry()
        self.assertGreater(len(json.dumps(value).encode()), 256 * 1024)
        self.assertEqual(6000, len(value['lanes'][0]['centerline']))
        self.assertTrue(self.requests[0].startswith(b'GET /api/engine/exam/map-geometry/readback HTTP/1.1'))

    async def test_declared_response_over_map_budget_is_rejected(self):
        self.mode = 'oversize'
        with self.assertRaises(EngineGatewayError) as error: await self.client.native_map_geometry()
        self.assertIn('response', str(error.exception))
        self.assertEqual(1, len(self.requests))
