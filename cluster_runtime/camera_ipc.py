"""Bounded subprocess frames and timeouts for the camera and video workers."""
import json
import os
import struct
import sys
import sysconfig
import threading

from .camera_profiles import validate_intra_op_threads


def _read_exact(stream, count):
    if count <= 0:
        return b''
    first = stream.read(count)
    if not first:
        raise EOFError('Camera inference process closed its output')
    # Buffered process pipes normally return the entire payload at once. Keep
    # that bytes object instead of copying every raw BGRA frame twice.
    if len(first) == count:
        return first
    chunks = bytearray(first)
    while len(chunks) < count:
        part = stream.read(count - len(chunks))
        if not part:
            raise EOFError('Camera inference process closed its output')
        chunks.extend(part)
    return bytes(chunks)


def _read_packet(stream):
    length = struct.unpack('<I', _read_exact(stream, 4))[0]
    if not 0 < length <= 1024 * 1024:
        raise ValueError('Invalid inference result header length')
    header = json.loads(_read_exact(stream, length))
    payload_size = header.get('payload_bytes', 0)
    if not isinstance(payload_size, int) or not 0 <= payload_size <= 8 * 1024 * 1024:
        raise ValueError('Invalid preview payload length')
    return header, _read_exact(stream, payload_size)


def _process_call(process, callback, timeout):
    """A stalled native worker cannot leave a permanent silent wait."""
    timed_out = threading.Event()
    def expire():
        timed_out.set()
        if process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass
    timer = threading.Timer(timeout, expire)
    timer.daemon = True
    timer.start()
    try:
        packet = callback()
        if timed_out.is_set():
            raise TimeoutError('Camera inference worker exceeded its response deadline')
        return packet
    except (EOFError, OSError):
        if timed_out.is_set():
            raise TimeoutError('Camera inference worker exceeded its response deadline') from None
        raise
    finally:
        timer.cancel()


def _receive_packet(process, timeout):
    return _process_call(process, lambda: _read_packet(process.stdout), timeout)


def _exchange_packet(process, header, raw, timeout=10.):
    """Deadline covers pipe write as well as native model/read waiting."""
    def exchange():
        body = json.dumps(header, allow_nan=False, separators=(',', ':')).encode('utf-8')
        process.stdin.write(struct.pack('<I', len(body)) + body)
        process.stdin.write(raw)
        process.stdin.flush()
        return _read_packet(process.stdout)
    return _process_call(process, exchange, timeout)


def _worker_launch(worker, model, model_profile=None, intra_op_threads=1):
    # Windows venv python.exe is a launcher which spawns its base Python.
    # Killing that launcher does not reliably kill the process holding the
    # pipe handles. Launch the base interpreter directly and explicitly expose
    # this venv's installed wheels instead, so terminate targets the owner.
    interpreter = getattr(sys, '_base_executable', None) or sys.executable
    environment = os.environ.copy()
    library = sysconfig.get_paths()['purelib']
    previous = environment.get('PYTHONPATH')
    environment['PYTHONPATH'] = library + (os.pathsep + previous if previous else '')
    environment['PYTHONUNBUFFERED'] = '1'
    command = [interpreter, '-u', str(worker), str(model)]
    if model_profile is not None:
        command.extend((model_profile, str(validate_intra_op_threads(intra_op_threads))))
    return command, environment


def _validate_worker_ready(ready, profile, intra_op_threads=1):
    if ready.get('type') != 'ready':
        raise RuntimeError(ready.get('error') or 'Camera model did not initialize')
    for key, expected in profile.metadata(intra_op_threads=intra_op_threads).items():
        if ready.get(key) != expected:
            raise ValueError(f'Camera worker {key} does not match selected model profile')
