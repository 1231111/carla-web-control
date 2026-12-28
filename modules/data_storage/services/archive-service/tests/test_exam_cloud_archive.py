"""Archive rejects substituted four-car service receipts and ACKs."""
from copy import deepcopy
import pytest

from cold_archive.exam_archive import ExamArchive
from cluster_runtime.exam_contracts import canonical_hash, output_header
from cluster_runtime.input_catalog import fixed_check_frame


VEHICLES = ["ego", "v2", "v3", "v4"]


def evidence():
    selected = {"control": [{"inputId": k, "frequencyHz": 20., "required": True} for k in ("ego_state", "target_speed")],
        "cloud_control": [{"inputId": "cloud_bsm", "frequencyHz": 20., "required": True}]}
    objects = [{"id": kind, "type": kind, "version": "fixture-1", "configurationHash": "a"*64,
        "deadlineMs": 1000., "outputMode": "control" if kind == "control" else "commands", "selectedInputs": selected[kind]}
        for kind in ("cloud_control", "control")]
    binding = {"contractVersion": "aw-hil.cloud-exam-run/1", "runId": "cloud-run", "vehicleIds": VEHICLES,
        "implementationVersion": "fixture-1", "configurationHash": "a"*64, "selectedInputs": selected["cloud_control"],
        "deadlineMs": 1000., "runner": "external", "constraints": {"maxSpeedMps": 5., "allowedLanes": [],
            "priorityOrder": VEHICLES, "conflictZones": []}}
    frozen = {"contractVersion": "aw-hil.exam-run/1", "runId": "cloud-run", "mode": "cloud-four", "testedVehicleIds": VEHICLES,
        "cloudBinding": binding, "objects": objects, "scenario": {"actors": [{"id": v, "role": "ego" if i == 0 else "traffic"} for i,v in enumerate(VEHICLES)]}}
    rows = []
    for vehicle in VEHICLES:
        request = fixed_check_frame("control", selected["control"])
        request.update(runId="cloud-run", vehicleId=vehicle)
        output = {**output_header(request, "control"), "control": {"throttle": 0., "brake": 1., "steer": 0.}}
        truth = {"contractVersion": "aw-hil.ground-truth/1", "runId": "cloud-run", "vehicleId": vehicle,
            "frameId": 1, "simTimeSec": 0., "ego": {}, "objects": [], "trafficLights": [], "collisions": [], "coverage": {}}
        rows.append({"vehicleId": vehicle, "groundTruth": truth, "control": output["control"],
            "controlReadback": {"nativeFrameId": 2, **output["control"]}, "exchanges": [{"algorithmId": "control",
                "implementationVersion": "fixture-1", "configurationHash": "a"*64, "input": request, "output": output,
                "latencyMs": 1., "status": "ok", "reason": ""}]})
    request = fixed_check_frame("cloud_control", selected["cloud_control"])
    request.update(runId="cloud-run", vehicleId="ego")
    data = request["inputs"]["cloud_bsm"]["data"]
    for item, vehicle in zip(data["vehicles"], VEHICLES): item["vehicleId"] = vehicle
    data.update(constraints=binding["constraints"], conflictZones=[])
    output = {**output_header(request, "cloud_control"), "commands": [{"vehicleId": v, "action": "stop",
        "targetSpeedMps": 0., "targetLane": None, "priority": i, "validUntilFrame": 1} for i,v in enumerate(VEHICLES)]}
    base = {"contractVersion": "aw-hil.cloud-command-acks/1", "runId": "cloud-run", "frameId": 1, "simTimeSec": 0.}
    def ack(stage):
        native = stage == "native-readback"
        return {**base, "stage": stage, "acks": [{"vehicleId": c["vehicleId"], "commandHash": canonical_hash(c),
            "accepted": True, "reason": "", "nativeFrameId": 2 if native else None,
            "source": "carla-control-readback" if native else "vehicle-constraint-router"} for c in output["commands"]]}
    applied, native = ack("constraint-applied"), ack("native-readback")
    receipt = {"contractVersion": "aw-hil.cloud-exam-run/1", "runId": "cloud-run", "frameId": 1, "simTimeSec": 0.,
        "binding": binding, "commands": output["commands"], "auditHash": "b"*64, "productionAccepted": False}
    cloud = {"algorithmId": "cloud_control", "implementationVersion": "fixture-1", "configurationHash": "a"*64,
        "input": request, "output": output, "latencyMs": 1., "status": "ok", "reason": "",
        "serviceReceipt": {**receipt, "state": "awaiting-constraint-ack"},
        "constraintAck": {"request": applied, "receipt": {**receipt, "state": "awaiting-native-ack", "acks": {"constraint-applied": applied}}},
        "nativeAck": {"request": native, "receipt": {**receipt, "state": "ready", "acks": {"constraint-applied": applied, "native-readback": native}}}}
    return frozen, {"contractVersion": "aw-hil.exam-evidence-frame/1", "runId": "cloud-run", "frameId": 1,
        "simTimeSec": 0., "worldId": "9", "vehicles": rows, "cloudExchange": cloud}


def test_four_car_cloud_exact_aggregate_archives_and_replays(tmp_path):
    frozen, frame = evidence()
    archive = ExamArchive(tmp_path)
    archive.freeze("cloud-run", frozen); archive.append_frame("cloud-run", frame)
    archive.seal("cloud-run", {"runId": "cloud-run", "status": "completed"})
    assert archive.archive("cloud-run")["timeline"] == [frame]


def test_explicit_cloud_policy_is_preserved_and_cannot_change_in_exchange(tmp_path):
    frozen, frame = evidence()
    policy = 'aw-hil.shared-conflict-reservation/1'
    frozen['objects'][0]['policyVersion'] = policy
    frozen['cloudBinding']['policyVersion'] = policy
    frame['cloudExchange']['policyVersion'] = policy
    archive = ExamArchive(tmp_path/'valid');archive.freeze('cloud-run',frozen)
    archive.append_frame('cloud-run',frame)
    for index, change in enumerate((lambda f:f['cloudExchange'].pop('policyVersion'),
                                    lambda f:f['cloudExchange'].update(policyVersion='aw-hil.cooperative/1'))):
        bad = deepcopy(frame);change(bad)
        other = ExamArchive(tmp_path/str(index));other.freeze('cloud-run',frozen)
        with pytest.raises(ValueError,match='frozen cloud policy'):other.append_frame('cloud-run',bad)


@pytest.mark.parametrize("mutate", [
    lambda f: f["cloudExchange"]["serviceReceipt"].update(runId="other"),
    lambda f: f["cloudExchange"]["serviceReceipt"].update(productionAccepted=True),
    lambda f: f["cloudExchange"]["serviceReceipt"].update(auditHash="invalid"),
    lambda f: f["cloudExchange"]["serviceReceipt"].update(commands=[]),
    lambda f: f["cloudExchange"].update(status="rejected"),
    lambda f: f["cloudExchange"].update(latencyMs=1001.),
    lambda f: f["cloudExchange"]["nativeAck"]["request"].update(simTimeSec=.05),
    lambda f: f["cloudExchange"]["nativeAck"]["request"]["acks"][0].update(commandHash="f"*64),
    lambda f: f["cloudExchange"]["nativeAck"]["request"]["acks"][0].update(nativeFrameId=3),
    lambda f: f["cloudExchange"]["nativeAck"]["request"]["acks"][0].update(source="software-stage"),
    lambda f: f["cloudExchange"]["constraintAck"]["request"]["acks"][0].update(accepted=False),
    lambda f: f["cloudExchange"]["nativeAck"]["receipt"].update(state="awaiting-native-ack"),
    lambda f: f["vehicles"][2].update(exchanges=[]),
    lambda f: f["vehicles"][1]["exchanges"][0].update(status="ok", latencyMs=1001),
    lambda f: f["vehicles"][1]["exchanges"][0].pop("status"),
    lambda f: f["vehicles"][1]["controlReadback"].update(nativeFrameId=1),
    lambda f: f["vehicles"][1]["controlReadback"].update(steer=.1),
    lambda f: f["vehicles"][1].pop("controlReadback"),
    lambda f: f["vehicles"][1]["exchanges"][0]["input"]["inputs"]["target_speed"].update(data=2.),
    lambda f: f["vehicles"][1]["control"].update(steer=.1),
    lambda f: f.update(authoringFrame={"frame": 3, "simulationTime": .05}),
    lambda f: f.update(authoringFrame={"frame": 2, "simulationTime": .05, "sceneScript": {
        "schemaVersion": "aw-hil.scene-script-frame/2", "runId": "other", "frameId": 2, "simTimeSec": .05, "inputFrameId": 1}}),
])
def test_cloud_receipt_and_ack_tamper_rejected(tmp_path, mutate):
    frozen, frame = evidence()
    mutate(frame)
    archive = ExamArchive(tmp_path); archive.freeze("cloud-run", frozen)
    with pytest.raises(ValueError): archive.append_frame("cloud-run", frame)
