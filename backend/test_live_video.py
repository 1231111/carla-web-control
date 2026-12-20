"""Video process, admission and lifecycle fixtures; no CARLA/app import."""
from __future__ import annotations

import asyncio
import ast
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from PIL import Image

from backend.infrastructure.video.live_encoder import LiveVideoEncoder, SharedCameraImage
from backend.infrastructure.video.encoding import FrameEncoder
from backend.infrastructure.perception.camera_detector import _worker_launch


SOURCE = (32,26,7,True)
CONFIG = {'fps':15,'quality':90,'width':2560,'height':1440}


def until(predicate, timeout=8):
    end = time.monotonic()+timeout
    while time.monotonic()<end:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError('Timed out waiting for live-video worker')


class Input:
    width,height,frame,timestamp = 4,2,1,1.
    def __init__(self, frame=1):
        self.frame,self.reads = frame,0
    @property
    def raw_data(self):
        self.reads += 1
        return bytes([0,0,255,255])*(self.width*self.height)


def packet(frame=1, source=SOURCE, demand=None, fault=None):
    return {'source':source,'revision':1,'frame':frame,'width':4,'height':2,
            'config':CONFIG,'demand':demand or {'mjpg':True,'h264':False}, 'fault':fault or {}}


FIXTURE = '''import json,os,struct,sys,time
def read(n):
 b=bytearray()
 while len(b)<n:
  c=sys.stdin.buffer.read(n-len(b))
  if not c: raise EOFError()
  b.extend(c)
 return bytes(b)
def write(h,p=b''):
 h['payload_bytes']=len(p); b=json.dumps(h).encode(); sys.stdout.buffer.write(struct.pack('<I',len(b))+b+p); sys.stdout.buffer.flush()
write({'type':'ready','pid':os.getpid()})
mode=sys.argv[1]
if mode=='no-read':
 while True: time.sleep(1)
while True:
 try: h=json.loads(read(struct.unpack('<I',read(4))[0])); raw=read(h['payload_bytes'])
 except EOFError: break
 if mode=='busy':
  t=time.monotonic()+5
  while time.monotonic()<t: pass
 if mode=='slow': time.sleep(.2)
 if mode=='exit': sys.exit(2)
 p=('fixture-'+str(h['frame'])).encode()
 write({'type':'result','source':h['source'],'revision':h['revision'],'frame':h['frame'],
  'jpeg_bytes':len(p),'h264_bytes':0,'codec':'','metrics':{'worker_processing_ms':200 if mode=='slow' else 1}},p)
'''


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.now=[10.]
        self.encoder=LiveVideoEncoder(clock=lambda:self.now[0])
        self.encoder.set_source(SOURCE)
    def tearDown(self):
        self.encoder.stop()

    def test_no_subscription_wrong_source_and_rate_reject_before_raw_getter(self):
        image=Input()
        self.assertFalse(self.encoder.submit_image(image,SOURCE,CONFIG))
        self.assertEqual(image.reads,0)
        token=self.encoder.subscribe('mjpg')
        self.assertFalse(self.encoder.submit_image(image,(33,26,7,True),CONFIG))
        self.assertEqual(image.reads,0)
        self.assertTrue(self.encoder.submit_image(image,SOURCE,CONFIG))
        newer=Input(2)
        self.assertFalse(self.encoder.submit_image(newer,SOURCE,CONFIG))
        self.assertEqual(newer.reads,0)
        self.encoder.unsubscribe(token)
        self.now[0]+=.2
        self.assertFalse(self.encoder.submit_image(newer,SOURCE,CONFIG))
        self.assertEqual(newer.reads,0)

    def test_snapshot_lease_is_shared_and_jpeg_has_a_fresh_scoped_frame(self):
        self.assertIsNone(self.encoder.snapshot_jpeg(SOURCE))
        self.assertIsNone(self.encoder.snapshot_jpeg(SOURCE))
        self.assertEqual(self.encoder.snapshot()['subscriptions']['mjpg'], 1)
        self.assertTrue(self.encoder.submit_image(Input(12), SOURCE, CONFIG))
        packet, self.encoder._pending = self.encoder._pending, None
        result = {'source': SOURCE, 'revision': packet['revision'], 'frame': 12, 'jpeg_bytes': 4, 'h264_bytes': 0}
        self.encoder._publish(packet, result, b'jpeg')
        self.assertEqual(self.encoder.snapshot_jpeg(SOURCE), (12, b'jpeg'))
        self.now[0] += 3
        self.assertIsNone(self.encoder.snapshot_jpeg(SOURCE))
        self.now[0] += 3
        self.encoder.start()
        until(lambda: self.encoder.snapshot()['subscriptions']['mjpg'] == 0)
        self.assertIsNone(self.encoder.snapshot_jpeg((35, 26, 8, True)))
        self.encoder.snapshot_jpeg(SOURCE)
        self.encoder.set_source((35, 26, 8, True))
        self.assertIsNone(self.encoder.snapshot_jpeg(SOURCE))
        self.assertEqual(self.encoder.snapshot()['subscriptions']['mjpg'], 0)

    def test_nominal_rate_preserves_jittered_native_frames(self):
        self.encoder.subscribe('mjpg')
        config = {**CONFIG, 'fps': 20}
        for frame in range(101):
            jitter = 0 if frame == 0 else (-.002 if frame % 2 else .002)
            self.now[0] = 10. + frame * .05 + jitter
            self.assertTrue(self.encoder.submit_image(Input(frame), SOURCE, config), frame)
        self.assertEqual(self.encoder.snapshot()['input_skipped'], 0)

    def test_wait_for_jpeg_resolves_on_worker_publish_and_source_change(self):
        def publish():
            self.assertTrue(self.encoder.submit_image(Input(12), SOURCE, CONFIG))
            packet, self.encoder._pending = self.encoder._pending, None
            result = {'source': SOURCE, 'revision': packet['revision'], 'frame': 12, 'jpeg_bytes': 4, 'h264_bytes': 0}
            self.encoder._publish(packet, result, b'jpeg')

        async def verify():
            task = asyncio.create_task(self.encoder.wait_snapshot_jpeg(SOURCE, 11, 200))
            await asyncio.sleep(0)
            await asyncio.to_thread(publish)
            self.assertEqual(await task, (12, b'jpeg'))
            task = asyncio.create_task(self.encoder.wait_snapshot_jpeg(SOURCE, 12, 200))
            await asyncio.sleep(0)
            await asyncio.to_thread(self.encoder.set_source, (35, 26, 8, True))
            self.assertIsNone(await task)
            self.assertEqual(len(self.encoder._snapshot_waiters), 0)

        asyncio.run(verify())

    def test_wait_for_jpeg_timeout_and_cancellation_free_the_observer(self):
        async def verify():
            self.assertIsNone(await self.encoder.wait_snapshot_jpeg(SOURCE, 99, 1))
            self.assertEqual(len(self.encoder._snapshot_waiters), 0)
            task = asyncio.create_task(self.encoder.wait_snapshot_jpeg(SOURCE, 99, 200))
            await asyncio.sleep(0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(len(self.encoder._snapshot_waiters), 0)

        asyncio.run(verify())

    def test_faster_camera_respects_configured_average_and_stalls_do_not_allow_bursts(self):
        self.encoder.subscribe('mjpg')
        config = {**CONFIG, 'fps': 20}
        admitted = []
        for frame in range(151):
            self.now[0] = 10. + frame / 30.
            image = Input(frame)
            if self.encoder.submit_image(image, SOURCE, config):
                admitted.append(frame)
            else:
                self.assertEqual(image.reads, 0)
        self.assertEqual(len(admitted), 101)
        self.now[0] += 2.
        self.assertTrue(self.encoder.submit_image(Input(200), SOURCE, config))
        self.now[0] += .002
        self.assertFalse(self.encoder.submit_image(Input(201), SOURCE, config))
        self.now[0] += .048
        self.assertTrue(self.encoder.submit_image(Input(202), SOURCE, config))
        self.assertFalse(self.encoder.submit_image(Input(201), SOURCE, config))

    def test_pending_is_latest_only_and_shared_getter_reads_once(self):
        self.encoder.subscribe('mjpg')
        original=Input(); image=SharedCameraImage(original)
        self.assertEqual(image.raw_data,image.raw_data)
        self.assertTrue(self.encoder.submit_image(image,SOURCE,CONFIG))
        self.assertEqual(original.reads,1)
        for frame in range(2,12):
            self.now[0]+=.1
            self.assertTrue(self.encoder.submit_image(Input(frame),SOURCE,CONFIG))
        self.assertEqual(self.encoder._pending['frame'],11)
        self.assertEqual(self.encoder.snapshot()['pending_frames'],1)
        self.assertEqual(self.encoder.snapshot()['replaced_pending'],10)
        self.assertEqual(self.encoder._pending['config']['quality'],90)

    def test_source_revision_and_out_of_order_output_cannot_publish(self):
        self.encoder.subscribe('mjpg')
        self.encoder.submit_image(Input(),SOURCE,CONFIG)
        incoming=self.encoder._pending
        result={'source':SOURCE,'revision':incoming['revision'],'frame':1,'jpeg_bytes':1,'h264_bytes':0}
        self.assertTrue(self.encoder._publish(incoming,result,b'a'))
        self.assertFalse(self.encoder._publish(incoming,result,b'b'))
        self.encoder.set_source((35,26,8,True))
        self.assertFalse(self.encoder._publish(incoming,result,b'c'))
        self.assertIsNone(self.encoder.jpeg())
        self.assertIsNone(self.encoder._pending)

    def test_h264_subscribers_have_independent_bounded_fanout(self):
        one=self.encoder.subscribe('h264'); two=self.encoder.subscribe('h264')
        for frame in range(1,9):
            self.now[0]+=.1
            self.encoder.submit_image(Input(frame),SOURCE,CONFIG)
            incoming=self.encoder._pending
            result={'source':SOURCE,'revision':incoming['revision'],'frame':frame,'jpeg_bytes':0,'h264_bytes':1,'h264_keyframe':True}
            self.encoder._publish(incoming,result,bytes([frame]))
        self.assertEqual(len(self.encoder._tokens[one]['chunks']),8)
        self.assertEqual(self.encoder.h264_chunk(one),bytes([1]))
        self.assertEqual(self.encoder.h264_chunk(two),bytes([1]))
        self.encoder.unsubscribe(one)
        self.assertEqual(self.encoder.snapshot()['subscriptions']['h264'],1)
        self.assertEqual(self.encoder.h264_chunk(two),bytes([2]))

    def test_new_h264_subscriber_waits_keyframe_and_slow_one_disconnects_without_corrupting_others(self):
        slow=self.encoder.subscribe('h264'); fast=self.encoder.subscribe('h264')
        for frame in range(1,13):
            self.now[0]+=.1
            self.encoder.submit_image(Input(frame),SOURCE,CONFIG)
            incoming=self.encoder._pending
            result={'source':SOURCE,'revision':incoming['revision'],'frame':frame,'jpeg_bytes':0,'h264_bytes':1,'h264_keyframe':frame==2}
            self.encoder._publish(incoming,result,bytes([frame]))
            self.assertEqual(self.encoder.h264_chunk(fast),None if frame==1 else bytes([frame]))
        with self.assertRaisesRegex(RuntimeError,'too slow'):
            self.encoder.h264_chunk(slow)
        self.assertEqual(self.encoder.snapshot()['slow_subscribers_disconnected'],1)

    def test_bootstrap_callback_shares_one_lazy_raw_read_with_existing_detector(self):
        from backend.infrastructure.perception.camera_detector import CameraDetector
        tree=ast.parse((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py").read_text(encoding='utf-8-sig'))
        nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('camera_callback','record_raw_sensor')]
        detector=CameraDetector(monotonic=lambda:self.now[0])
        token=self.encoder.subscribe('mjpg')
        ns={'time':time,'SharedCameraImage':SharedCameraImage,'_live_video_encoder':self.encoder,
            '_camera_detector':detector,'telemetry_source_matches':lambda *args:True,
            '_sensor_telemetry':NS(record=lambda *args:None,mark_error=lambda *args:self.fail(str(args))),
            'camera_fault_config':lambda:{'enabled':True,'fault':'none'},
            'state':NS(stream_config=CONFIG,last_error=None,world=NS(id=77))}
        exec(compile(ast.Module(body=nodes,type_ignores=[]),'isolated-camera-callback','exec'),ns)
        try:
            image=Input()
            ns['camera_callback'](image,SOURCE)
            self.assertEqual(image.reads,1)
            self.assertIs(detector._pending['raw'],self.encoder._pending['raw'])
            self.assertIn('callback_ms',self.encoder.snapshot()['metrics'])
            self.encoder.unsubscribe(token)
            skipped=Input(2)
            ns['camera_callback'](skipped,SOURCE)
            self.assertEqual(skipped.reads,0,'no live subscriber and detector rate gate must skip raw access')
            recorded = []
            self.encoder.subscribe('mjpg')
            self.now[0] += 1.
            ns['raw_sensor_archive'] = NS(active=True, ingest=lambda *args: recorded.append(args))
            observed = Input(3)
            ns['camera_callback'](observed, SOURCE)
            self.assertEqual(observed.reads, 1)
            self.assertEqual(recorded[0][:3], ('camera', ('77', *SOURCE[:3]), 3))
            self.assertIs(recorded[0][4], self.encoder._pending['raw'])
        finally:
            detector.stop()

    def test_native_radar_fans_out_the_same_callback_bytes_only_for_current_source(self):
        tree = ast.parse((Path(__file__).resolve().parents[1] / "services/simulation-service/bootstrap.py").read_text(encoding="utf-8-sig"))
        nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name in {"record_raw_sensor", "sensor_telemetry_callback"}]
        live, archive = [], []
        namespace = {"state": NS(world=NS(id=77)), "telemetry_source_matches": lambda kind, token: token == SOURCE,
                     "_sensor_telemetry": NS(record=lambda *args: None),
                     "live_sensor_frames": NS(active=True, ingest=lambda *args: live.append(args)),
                     "raw_sensor_archive": NS(active=True, ingest=lambda *args: archive.append(args))}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "isolated-radar-callback", "exec"), namespace)
        payload = b"\x00" * 16
        packet = NS(raw_data=payload, frame=103, timestamp=23.15)
        callback = namespace["sensor_telemetry_callback"]
        callback("radar", packet, (*SOURCE[:2], SOURCE[2] + 1, SOURCE[3]))
        self.assertEqual((live, archive), ([], []))
        callback("radar", packet, SOURCE)
        self.assertEqual(live, archive)
        self.assertEqual(live[0][:4], ("radar", ("77", *SOURCE[:3]), 103, 23.15))
        self.assertIs(live[0][4], payload)
        self.assertEqual(live[0][5]["format"], "carla-radar-velocity-azimuth-altitude-depth-f32le")


class EncodingTests(unittest.TestCase):
    def test_original_size_quality_and_bgr_channels_are_kept(self):
        encoder=FrameEncoder()
        image=Input()
        result,payload=encoder.encode(packet(),image.raw_data)
        self.assertEqual((result['width'],result['height']),(4,2))
        decoded=Image.open(io.BytesIO(payload))
        self.assertEqual(decoded.size,(4,2))
        red,green,blue=decoded.getpixel((0,0))
        self.assertGreater(red,240); self.assertLess(green,10); self.assertLess(blue,10)
        self.assertEqual(result['h264_bytes'],0)
        self.assertGreaterEqual(result['metrics']['jpeg_ms'],0)
        encoder.close()

    def test_black_freeze_dropout_and_source_reset_are_real_image_operations(self):
        encoder=FrameEncoder(); red=Input().raw_data
        _,black=encoder.encode(packet(fault={'fault':'black'}),red)
        self.assertLess(max(Image.open(io.BytesIO(black)).getpixel((0,0))),12)
        _,frozen=encoder.encode(packet(fault={'fault':'freeze'}),red)
        _,again=encoder.encode(packet(frame=2,fault={'fault':'freeze'}),bytes([255,0,0,255])*8)
        self.assertEqual(frozen,again)
        _,reset=encoder.encode(packet(source=(35,26,8,True),fault={'fault':'freeze'}),bytes([255,0,0,255])*8)
        self.assertNotEqual(frozen,reset)
        with patch('backend.infrastructure.video.encoding.random.random',return_value=0.):
            result,payload=encoder.encode(packet(fault={'dropout':.5}),red)
            self.assertTrue(result['dropped']); self.assertEqual(payload,b'')
        encoder.close()

    def test_h264_fixture_receives_faulted_image_and_preserves_configured_parameters(self):
        captured=[]
        class FakeH264:
            codec_name='fixture_codec'
            def __init__(self,*args): captured.append(args)
            def encode(self,image):
                captured.append(image.getpixel((0,0)))
                return b'ts',{'h264_encode_ms':1.},True
            def close(self): captured.append('closed')
        encoder=FrameEncoder()
        with patch('backend.infrastructure.video.encoding.H264Encoder',FakeH264):
            result,payload=encoder.encode(packet(demand={'mjpg':False,'h264':True},fault={'fault':'black'}),Input().raw_data)
            self.assertEqual(captured[0],(4,2,15,4_000_000))
            self.assertEqual(captured[1],(2,4,6))
            self.assertEqual(payload,b'ts'); self.assertEqual(result['codec'],'fixture_codec')
            encoder.encode(packet(frame=2),Input().raw_data)
            self.assertIn('closed',captured)
        encoder.close()


class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.fixture=Path(self.directory.name)/'worker.py'
        self.fixture.write_text(FIXTURE,encoding='utf-8')
        self.instances=[]
    def tearDown(self):
        for instance in self.instances: instance.stop()
        self.directory.cleanup()
    def encoder(self,mode='slow',timeout=2):
        command,environment=_worker_launch(self.fixture,mode)
        instance=LiveVideoEncoder(worker_command=command,timeout=timeout)
        self.instances.append(instance)
        instance.set_source(SOURCE); instance.subscribe('mjpg'); instance.start()
        return instance

    def test_actual_worker_returns_original_2k_jpeg_and_stops_cleanly(self):
        instance=LiveVideoEncoder(timeout=8)
        self.instances.append(instance)
        instance.set_source(SOURCE); token=instance.subscribe('mjpg'); instance.start()
        image=Input(); image.width,image.height=2560,1440
        self.assertTrue(instance.submit_image(image,SOURCE,CONFIG))
        until(lambda:instance.snapshot()['status'] in ('live','fault'))
        self.assertEqual(instance.snapshot()['status'],'live',instance.snapshot())
        self.assertEqual(Image.open(io.BytesIO(instance.jpeg())).size,(2560,1440))
        process=instance._process
        self.assertIsNotNone(process)
        self.assertNotEqual(process.pid,os.getpid())
        self.assertIn('ipc_write_ms',instance.snapshot()['metrics'])
        self.assertIn('conversion_ms',instance.snapshot()['metrics'])
        instance.unsubscribe(token)
        until(lambda: process.poll() is not None)
        self.assertTrue(instance.stop())
        self.assertIsNone(instance._process)

    def test_slow_worker_does_not_block_reader_and_pending_remains_latest(self):
        instance=self.encoder()
        instance.submit_image(Input(1),SOURCE,CONFIG)
        until(lambda:instance._process is not None)
        costs=[]
        for frame in range(2,7):
            time.sleep(.075)
            instance.submit_image(Input(frame),SOURCE,CONFIG)
            t=time.perf_counter(); instance.snapshot(); costs.append(time.perf_counter()-t)
        until(lambda:(instance.snapshot()['latest'] or {}).get('frame')==6)
        self.assertLess(max(costs),.05)
        self.assertLessEqual(instance.snapshot()['pending_frames'],1)
        self.assertGreater(instance.snapshot()['replaced_pending'],0)

    def test_busy_worker_timeout_source_switch_and_stop_reclaim_actual_process(self):
        instance=self.encoder('busy',timeout=.35)
        instance.submit_image(Input(),SOURCE,CONFIG)
        until(lambda:instance._process is not None)
        process=instance._process
        t=time.perf_counter()
        for _ in range(50): instance.snapshot()
        self.assertLess(time.perf_counter()-t,.1)
        until(lambda:instance.snapshot()['status']=='fault')
        self.assertIn('deadline',instance.snapshot()['error'])
        until(lambda:process.poll() is not None)
        instance.set_source((35,26,8,True))
        self.assertIsNone(instance.jpeg())
        self.assertTrue(instance.stop())

    def test_source_switch_kills_inflight_and_old_output_cannot_restore_old_frame(self):
        instance=self.encoder('slow')
        instance.submit_image(Input(),SOURCE,CONFIG)
        until(lambda:instance._process is not None)
        process=instance._process
        replacement=(35,26,8,True)
        instance.set_source(replacement)
        instance.submit_image(Input(2),replacement,CONFIG)
        until(lambda:instance.snapshot()['status'] in ('live','fault'))
        self.assertEqual(instance.snapshot()['status'],'live',instance.snapshot())
        self.assertEqual(instance.jpeg(),b'fixture-2')
        self.assertEqual(instance.snapshot()['latest']['source'],list(replacement))
        self.assertIsNotNone(process.poll())

    def test_worker_exit_is_explicit_fault_and_write_deadline_is_bounded(self):
        for mode in ('exit','no-read'):
            with self.subTest(mode=mode):
                instance=self.encoder(mode,timeout=.35)
                image=Input(); image.width,image.height=1024,1024
                instance.submit_image(image,SOURCE,CONFIG)
                until(lambda:instance.snapshot()['status']=='fault')
                self.assertIsNone(instance.jpeg())
                self.assertTrue(instance.stop())

    @unittest.skipUnless(os.name=='nt','Windows parent handle watchdog')
    def test_parent_death_watchdog_exits_a_cpu_busy_child(self):
        import ctypes
        child = ("import os,sys,threading; "
                 "from backend.infrastructure.video.video_worker import monitor_parent; "
                 "threading.Thread(target=monitor_parent,args=(int(sys.argv[1]),),daemon=True).start(); "
                 "print('ready',flush=True); exec('while True: pass')")
        helper=Path(self.directory.name)/'owner.py'
        helper.write_text('import os,sys,subprocess,time\n'
                         f'p=subprocess.Popen([sys.executable,"-u","-c",{child!r},str(os.getpid())],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)\n'
                         'p.stdout.readline()\nprint(p.pid,flush=True)\ntime.sleep(30)\n',encoding='utf-8')
        command,environment=_worker_launch(helper,'unused')
        owner=subprocess.Popen(command,env=environment,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.argtypes=[ctypes.c_uint32,ctypes.c_int,ctypes.c_uint32]
        kernel.OpenProcess.restype=ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes=[ctypes.c_void_p,ctypes.c_uint32]
        kernel.CloseHandle.argtypes=[ctypes.c_void_p]
        kernel.TerminateProcess.argtypes=[ctypes.c_void_p,ctypes.c_uint32]
        handle=None
        try:
            child_pid=int(owner.stdout.readline())
            handle=kernel.OpenProcess(0x00100001,False,child_pid)
            self.assertTrue(handle)
            owner.terminate(); owner.wait(timeout=2)
            self.assertEqual(kernel.WaitForSingleObject(handle,5000),0,'watchdog must exit despite CPU busy encoding')
        finally:
            if owner.poll() is None: owner.terminate(); owner.wait(timeout=2)
            owner.stdout.close()
            if handle:
                if kernel.WaitForSingleObject(handle,0) != 0: kernel.TerminateProcess(handle,1)
                kernel.CloseHandle(handle)


class SubscriptionTests(unittest.IsolatedAsyncioTestCase):
    async def test_disconnect_during_send_closes_suspended_subscription_immediately(self):
        from backend.interfaces.http import peripheral_controller as module
        from starlette.requests import ClientDisconnect
        events=[]
        previous=module.peripheral_controller_dependencies
        module.configure_dependencies(module.PeripheralControllerDependencies(
            configure_stream=lambda _: {},configure_sensor=lambda _: {},ensure_camera_operation=lambda:None,
            get_last_frame=lambda:b'jpeg',subscribe_video=lambda kind:events.append('open') or 1,
            unsubscribe_video=lambda token:events.append('close')))
        disconnected=asyncio.Event()
        async def receive():
            await disconnected.wait()
            return {'type':'http.disconnect'}
        async def send(message):
            if message['type']=='http.response.body':
                disconnected.set()
                raise OSError('client disconnected during send')
        try:
            response=module.camera_stream()
            with self.assertRaises(Exception):
                await asyncio.wait_for(response({'type':'http','asgi':{'spec_version':'2.4'}},receive,send),1.)
            self.assertEqual(events,['open','close'])
        finally:
            module.peripheral_controller_dependencies=previous

    async def test_generators_release_subscriptions_on_close_and_cancellation(self):
        from backend.interfaces.http import peripheral_controller as module
        events=[]
        previous=module.peripheral_controller_dependencies
        module.configure_dependencies(module.PeripheralControllerDependencies(
            configure_stream=lambda _: {}, configure_sensor=lambda _: {}, ensure_camera_operation=lambda:None,
            get_last_frame=lambda:b'jpeg',get_h264_chunk=lambda token:b'ts',
            subscribe_video=lambda kind:events.append(('open',kind)) or len(events),
            unsubscribe_video=lambda token:events.append(('close',token))))
        try:
            for call in (module.camera_stream,module.camera_h264_stream):
                response=call(); iterator=response.body_iterator
                self.assertTrue(await anext(iterator))
                await iterator.aclose()
            self.assertEqual([x[0] for x in events],['open','close','open','close'])
            module.peripheral_controller_dependencies.get_last_frame=lambda:None
            response=module.camera_stream(); task=asyncio.create_task(anext(response.body_iterator))
            await asyncio.sleep(.02); task.cancel()
            with self.assertRaises(asyncio.CancelledError): await task
            self.assertEqual(events[-1][0],'close')
        finally:
            module.peripheral_controller_dependencies=previous


if __name__=='__main__':
    unittest.main()
