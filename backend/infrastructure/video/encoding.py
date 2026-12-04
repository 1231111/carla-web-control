"""Worker-only JPEG/H264 implementation; never imported by bootstrap."""
from __future__ import annotations

import io
import random
import time

from PIL import Image

try:
    import av
except Exception:
    av = None


class H264Encoder:
    def __init__(self, width, height, fps, bitrate):
        self.codec_name = ''
        self.container = self.encoder = None
        self.pts = 0
        if av is None:
            raise RuntimeError('PyAV unavailable; MJPEG remains available')
        for candidate in ('h264_qsv', 'h264_nvenc', 'h264_amf', 'libx264'):
            try:
                trial = av.CodecContext.create(candidate, 'w')
                trial.width, trial.height = width, height
                trial.pix_fmt = 'nv12' if candidate in ('h264_qsv', 'h264_nvenc') else 'yuv420p'
                trial.bit_rate, trial.framerate, trial.gop_size = bitrate, fps, fps
                if candidate == 'libx264':
                    trial.options = {'preset': 'ultrafast', 'tune': 'zerolatency', 'threads': '1',
                                     'x264-params': 'repeat-headers=1'}
                trial.open()
                self.encoder, self.codec_name = trial, candidate
                break
            except Exception:
                continue
        if self.encoder is None:
            raise RuntimeError('No usable H264 encoder')
        self.buffer = io.BytesIO()
        self.container = av.open(self.buffer, mode='w', format='mpegts',
                                 options={'mpegts_flags': '+resend_headers+pat_pmt_at_frames'})
        self.stream = self.container.add_stream(self.codec_name, rate=fps)
        self.stream.width, self.stream.height = width, height
        self.stream.pix_fmt, self.stream.bit_rate = self.encoder.pix_fmt, bitrate

    def encode(self, image):
        started = time.perf_counter()
        frame = av.VideoFrame.from_image(image)
        frame = frame.reformat(width=image.width, height=image.height, format=self.encoder.pix_fmt)
        converted = time.perf_counter()
        frame.pts = self.pts
        self.pts += 1
        packets = self.encoder.encode(frame)
        keyframe = any(packet.is_keyframe for packet in packets)
        encoded = time.perf_counter()
        for packet in packets:
            packet.stream = self.stream
            self.container.mux(packet)
        self.buffer.seek(0)
        data = self.buffer.read()
        self.buffer.seek(0); self.buffer.truncate(0)
        return data, {'h264_convert_ms': (converted-started)*1000,
                      'h264_encode_ms': (encoded-converted)*1000,
                      'h264_mux_ms': (time.perf_counter()-encoded)*1000}, keyframe

    def close(self):
        if self.container is not None:
            try:
                self.container.close()
            except Exception:
                pass
        self.container = self.encoder = None


class FrameEncoder:
    def __init__(self):
        self.key = self.h264_key = None
        self.h264 = self.frozen = None
        self.h264_error = None

    def close(self):
        if self.h264 is not None:
            self.h264.close()
        self.h264 = self.frozen = None
        self.h264_key = self.key = None
        self.h264_error = None

    def encode(self, header, raw):
        started = time.perf_counter()
        width, height = header['width'], header['height']
        config, fault_config = header['config'], header.get('fault') or {}
        key = (tuple(header['source']), width, height, config['fps'], config['quality'])
        if self.key != key:
            self.close(); self.key = key
        dropout = max(0., min(float(fault_config.get('dropout') or 0.), .95))
        if dropout and random.random() < dropout:
            return {'dropped': True, 'metrics': {'worker_processing_ms': (time.perf_counter()-started)*1000}}, b''
        fault = str(fault_config.get('fault') or 'none').lower()
        image = Image.frombytes('RGB', (width, height), raw, 'raw', 'BGRX')
        if fault in {'offline', '失灵', '断开', 'black', '黑屏', '遮挡'}:
            image = Image.new('RGB', (width, height), (2, 4, 6))
        elif fault in {'freeze', '冻结'}:
            if self.frozen is None:
                self.frozen = image.copy()
            image = self.frozen
        elif fault in {'noise', '噪声'}:
            image = image.effect_spread(max(1, int(float(fault_config.get('noise') or .05)*12)))
        if fault not in {'freeze', '冻结'}:
            self.frozen = None
        converted = time.perf_counter()
        jpeg, h264, keyframe = b'', b'', False
        metrics = {'conversion_ms': (converted-started)*1000}
        if header['demand']['mjpg']:
            buffer = io.BytesIO()
            image.save(buffer, format='JPEG', quality=config['quality'], subsampling=2, optimize=False)
            jpeg = buffer.getvalue()
        jpeg_done = time.perf_counter()
        metrics['jpeg_ms'] = (jpeg_done-converted)*1000
        if header['demand']['h264']:
            if self.h264_key != key:
                if self.h264 is not None:
                    self.h264.close()
                self.h264_key, self.h264_error = key, None
                try:
                    bitrate = max(4_000_000, min(20_000_000, int(width*height*config['fps']*.25)))
                    self.h264 = H264Encoder(width, height, config['fps'], bitrate)
                except Exception as exc:
                    self.h264, self.h264_error = None, str(exc)
            if self.h264 is not None:
                try:
                    h264, phase_metrics, keyframe = self.h264.encode(image)
                    metrics.update(phase_metrics)
                except Exception as exc:
                    self.h264_error = str(exc)
                    self.h264.close(); self.h264 = None
        elif self.h264 is not None:
            self.h264.close(); self.h264 = self.h264_key = None
        metrics['worker_processing_ms'] = (time.perf_counter()-started)*1000
        return {'jpeg_bytes': len(jpeg), 'h264_bytes': len(h264), 'width': width, 'height': height,
                'h264_keyframe': keyframe,
                'codec': self.h264.codec_name if self.h264 is not None else '',
                'h264_error': self.h264_error, 'metrics': metrics}, jpeg+h264
