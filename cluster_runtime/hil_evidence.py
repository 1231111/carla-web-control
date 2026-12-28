"""Bounded HIL evidence contract, separate from strict candidate control output."""
from copy import deepcopy
import json
import math
import re
from .exam_contracts import HEADER_FIELDS, keys, identifier, number, validate_header, safe_stop

VERSION = "aw-hil.hil-frame-evidence/1"
MAX_BYTES = 96*1024
SHA = re.compile(r"[a-f0-9]{64}\Z")
STATUS_FIELDS = {"model","serialNumber","firmwareVersion","softwareVersion","mappingVersion","powered",
    "heartbeatSequence","voltage","temperatureC","faultCodes","emergencyStop","interlock","signalReadback",
    "emergencyStopTestPassed","fixtureOnly"}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def signal_values(value):
    need(type(value) is dict and len(value)<=128,"bounded hardware signal object required")
    for name, item in value.items():
        identifier(name)
        if type(item) in (int,float):
            number(item,-1e12,1e12,"hardware signal")
        elif type(item) is dict:
            from .exam_contracts import binary_ref
            binary_ref(item)
        else:
            raise ValueError("hardware signal must be numeric or immutable binary reference")


def status_readback(value):
    keys(value, STATUS_FIELDS,field="hardware status readback")
    for name in ("model","serialNumber","firmwareVersion","softwareVersion","mappingVersion"):
        identifier(value[name],name)
    for name in ("powered","emergencyStop","interlock","signalReadback","emergencyStopTestPassed","fixtureOnly"):
        need(type(value[name]) is bool,"hardware status boolean required")
    need(type(value["heartbeatSequence"]) is int and 0<=value["heartbeatSequence"]<2**53,"heartbeat count invalid")
    number(value["voltage"],0,1000,"voltage");number(value["temperatureC"],-100,300,"temperature")
    need(type(value["faultCodes"]) is list and len(value["faultCodes"])<=64
        and all(type(code) is str and 0<len(code)<=128 for code in value["faultCodes"]),"fault codes invalid")


def validate_hil_evidence(value, request, *, binding=None, session_id=None, allow_unavailable=True):
    """Validate what was actually reported, without asserting physical truth."""
    required={"contractVersion","runId","vehicleId","frameId","simTimeSec","deviceId","sessionId","mappingVersion",
        "mappingSha256","configurationHash","status","reason","observationStatus","inputSignals","outputSignals",
        "headerReadback","statusReadback","monitoring","safety","hardwareStop","productionAccepted"}
    keys(value,required,field="HIL frame evidence")
    need(value["contractVersion"]==VERSION and value["productionAccepted"] is False,"HIL evidence version/acceptance invalid")
    for key in ("runId","vehicleId","frameId","simTimeSec"):
        need(value[key]==request[key],"HIL evidence differs from exact Run/vehicle/frame/time")
    for key in ("deviceId","sessionId","mappingVersion"):
        identifier(value[key],key)
    for key in ("mappingSha256","configurationHash"):
        need(type(value[key]) is str and SHA.fullmatch(value[key]),"HIL binding digest invalid")
    if binding:
        need(value["deviceId"]==binding["deviceId"] and value["configurationHash"]==binding["deviceConfigurationHash"]
            and value["mappingVersion"]==binding["mappingVersion"],"HIL evidence differs from frozen hardware binding")
        if binding.get('mappingSha256')is not None:
            need(value['mappingSha256']==binding['mappingSha256'],'HIL signal mapping digest differs from frozen binding')
    if session_id is not None:
        need(value["sessionId"]==session_id,"HIL evidence session differs")
    need(value["status"] in {"ok","rejected"} and type(value["reason"]) is str and len(value["reason"])<=1024,"HIL status/reason invalid")
    need(value["observationStatus"] in {"received","received-invalid","unavailable"},"HIL observation status invalid")
    signal_values(value["inputSignals"])
    if value["observationStatus"] in {"received","received-invalid"}:
        keys(value["headerReadback"],HEADER_FIELDS,field="hardware frame header")
        validate_header(value["headerReadback"])
        if value["observationStatus"]=="received":
            for key in HEADER_FIELDS:
                need(value["headerReadback"][key]==request[key],"HIL native header readback differs")
        else:
            need(value["status"]=="rejected","invalid hardware readback cannot support success")
        status_readback(value["statusReadback"]);signal_values(value["outputSignals"])
        monitor=value["monitoring"]
        keys(monitor,{"latencyMs","voltage","temperatureC","faultCodes","heartbeatSequence","frameId","fixtureOnly"},field="HIL monitoring")
        number(monitor["latencyMs"],0,60000,"hardware latency")
        need(monitor["frameId"]==request["frameId"],"hardware monitoring frame differs")
        for key in ("voltage","temperatureC","faultCodes","heartbeatSequence","fixtureOnly"):
            need(monitor[key]==value["statusReadback"][key],"hardware monitoring conflicts with raw status readback")
        if value["observationStatus"]=="received":
            need(value["statusReadback"]["mappingVersion"]==value["mappingVersion"],"hardware mapped status version differs")
    else:
        need(allow_unavailable and value["headerReadback"] is None and value["statusReadback"] is None
            and value["outputSignals"] is None and value["monitoring"] is None,"unavailable HIL evidence cannot fabricate observations")
    if value["status"]=="ok":
        need(value["observationStatus"]=="received" and value["statusReadback"]["fixtureOnly"] is False
            and value["safety"] is None and value["hardwareStop"] is None,"successful formal HIL evidence requires actual nonfixture readback")
        state=value['statusReadback']
        need(state['powered']is True and state['interlock']is True and state['signalReadback']is True
            and state['emergencyStopTestPassed']is True and state['emergencyStop']is False and state['faultCodes']==[],
            'HIL success conflicts with unsafe hardware status')
    else:
        need(bool(value["reason"]),"HIL rejection reason required")
        need(value["safety"]==safe_stop(request,value["reason"]),"HIL software safe-stop differs from exact frame/reason")
        stopped=value["hardwareStop"]
        need(type(stopped) is dict and set(stopped)=={"contractVersion","sessionId","status","reason","hardwareStopConfirmed","released"}
            and stopped["contractVersion"]=="aw-hil.hil/1" and stopped["sessionId"]==value["sessionId"]
            and stopped["status"]=="stopped" and stopped["reason"]==value["reason"]
            and type(stopped["hardwareStopConfirmed"]) is bool and stopped["released"] is True,"hardware stop receipt invalid")
    raw=json.dumps(value,allow_nan=False,separators=(",",":"),ensure_ascii=False).encode("utf8")
    need(len(raw)<=MAX_BYTES,"HIL evidence exceeds bounded size")
    return deepcopy(value)
