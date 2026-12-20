"""Check native JSON fidelity and production route wiring without bootstrap import."""
import ast
import asyncio
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

from fastapi import FastAPI

sys.path.insert(0, str(Path(__file__).resolve().parent))
from infrastructure.serialized_json import json_response


class SerializedJsonTests(unittest.TestCase):
    def test_all_points_and_precision_survive_the_wire_response(self):
        points = [[float(i), -i / 100, i / 1000] for i in range(60000)]
        payload = {'ok': True, 'points': points, 'intensities': [0.125] * len(points),
                   'metadata': {'sensor_id': 31}, 'message': '真实回波', 'count': len(points)}
        result = json_response(payload)
        decoded = json.loads(result.body)
        self.assertEqual(decoded, payload)
        self.assertEqual(decoded['points'][-1], [59999.0, -599.99, 59.999])
        self.assertEqual(result.media_type, 'application/json')
        self.assertEqual(result.headers['content-length'], str(len(result.body)))
        with self.assertRaises(ValueError):
            json_response({'invalid': float('nan')})

    def test_large_routes_wrap_existing_payload_functions_in_worker_response(self):
        tree = ast.parse((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py").read_text(encoding='utf-8-sig'))
        functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
        for name, payload in [('lidar_points_response', 'lidar_points'), ('lidar_road_response', 'lidar_road_geometry')]:
            node = functions[name]
            ns = {'json_response': json_response, payload: lambda *_: {'ok': True, 'count': 0}}
            node = ast.FunctionDef(name=node.name, args=node.args, body=node.body, decorator_list=[],
                                   returns=None, type_comment=None, type_params=[])
            exec(compile(ast.fix_missing_locations(ast.Module(body=[node], type_ignores=[])), '<route-fixture>', 'exec'), ns)
            self.assertEqual(json.loads(ns[name]().body), {'ok': True, 'count': 0})


class JsonEventLoopTests(unittest.IsolatedAsyncioTestCase):
    async def test_ready_response_bypasses_event_loop_recursive_encoder(self):
        app = FastAPI()
        loop_thread = threading.get_ident()
        worker_threads = []
        @app.get('/fixture')
        def fixture():
            worker_threads.append(threading.get_ident())
            return json_response({'points': [[i, 0, 0] for i in range(60000)]})
        sent = []
        async def receive():
            return {'type': 'http.request', 'body': b'', 'more_body': False}
        async def send(message):
            sent.append(message)
        scope = {'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1',
                 'method': 'GET', 'scheme': 'http', 'path': '/fixture', 'raw_path': b'/fixture',
                 'query_string': b'', 'root_path': '', 'headers': [],
                 'server': ('fixture', 80), 'client': ('fixture', 1)}
        with patch('fastapi.routing.serialize_response', side_effect=AssertionError('recursive event-loop encoding is forbidden')):
            await app(scope, receive, send)
        self.assertEqual(sent[0]['status'], 200)
        body = b''.join(item.get('body', b'') for item in sent if item['type'] == 'http.response.body')
        self.assertEqual(len(json.loads(body)['points']), 60000)
        self.assertNotEqual(worker_threads[0], loop_thread)


if __name__ == '__main__':
    unittest.main()
