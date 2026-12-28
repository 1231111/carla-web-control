"""TLS Ethernet protocol for real devices; CAN and fixtures never fake readiness."""
from __future__ import annotations
import importlib.util
import json
from pathlib import Path
import socket
import ssl
import struct
import time
from cluster_runtime.exam_contracts import MAX_FRAME_BYTES, bounded_json
from cluster_runtime.transport import strict_json

class DeviceBlocked(RuntimeError):
    pass
class DeviceFailure(RuntimeError):
    pass

class EthernetDevice:
    def __init__(self, configuration):self.configuration=configuration;self.socket=None
    def _connect(self, timeout):
        t=self.configuration["transport"]
        paths=[Path(t[k])for k in ("caFile","certFile","keyFile","tokenFile")]
        if not all(p.is_file()for p in paths):raise DeviceBlocked("missing Ethernet mTLS credentials")
        self.token=paths[3].read_text(encoding="ascii").strip()
        if len(self.token)<32:raise DeviceBlocked("invalid Ethernet credential")
        context=ssl.create_default_context(cafile=str(paths[0]));context.minimum_version=ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(paths[1]),str(paths[2]))
        try:self.socket=context.wrap_socket(socket.create_connection((t["host"],t["port"]),timeout=timeout),server_hostname=t["host"])
        except OSError as exc:raise DeviceBlocked("real Ethernet device unavailable: "+type(exc).__name__)from None
    def exchange(self, operation, payload, timeout):
        if self.socket is None:self._connect(timeout)
        deadline=time.monotonic()+timeout
        request=bounded_json({"contractVersion":"aw-hil.hil-wire/1","operation":operation,"authorization":"Bearer "+self.token,"payload":payload})
        def remaining():
            left=deadline-time.monotonic()
            if left<=0:raise TimeoutError("device deadline")
            self.socket.settimeout(left)
        def exact(size):
            result=bytearray()
            while len(result)<size:
                remaining();chunk=self.socket.recv(size-len(result))
                if not chunk:raise DeviceFailure("device disconnected")
                result.extend(chunk)
            return bytes(result)
        try:
            remaining();self.socket.sendall(struct.pack(">I",len(request))+request)
            size=struct.unpack(">I",exact(4))[0]
            if not 0<size<=MAX_FRAME_BYTES:raise DeviceFailure("device packet size")
            result=strict_json(exact(size))
            if type(result)is not dict:raise DeviceFailure("device reply must be object")
            return result
        except (OSError,ValueError,TimeoutError):self.close();raise DeviceFailure("Ethernet exchange not confirmed")from None
    def close(self):
        if self.socket is not None:
            try:self.socket.close()
            except OSError:pass
            self.socket=None

class CanDevice:
    def __init__(self,configuration,**options):
        from .can_transport import MappedCanDevice
        self.delegate=MappedCanDevice(configuration,**options)
    def exchange(self,*args):return self.delegate.exchange(*args)
    def close(self):self.delegate.close()

class FixtureDevice:
    """Only protocol tests; registration/check never reaches real ready."""
    def __init__(self,configuration):self.configuration=configuration
    def exchange(self,operation,payload,timeout):
        c=self.configuration
        state={"model":c["model"],"serialNumber":c["serialNumber"],"firmwareVersion":c["firmwareVersion"],"softwareVersion":c["softwareVersion"],"mappingVersion":c["mappingVersion"],
            "powered":True,"heartbeatSequence":1,"voltage":24.,"temperatureC":25.,"faultCodes":[],"emergencyStop":False,"interlock":True,"signalReadback":True,"emergencyStopTestPassed":True,"fixtureOnly":True}
        return state
    def close(self):pass

def device_transport(configuration):
    return {"ethernet":EthernetDevice,"can":CanDevice,"fixture":FixtureDevice}[configuration["transport"]["kind"]](configuration)
