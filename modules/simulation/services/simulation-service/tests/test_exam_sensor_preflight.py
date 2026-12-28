"""Sensor configuration rejects before world claim/spawn; native SDK substitutes."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from application.runtime.exam_sensor_preflight import validate_sensor_configuration
from application.runtime.exam_runtime import ExamRuntime
from tests.test_exam_script_integration import plan as exam_plan, Algorithms, Archive
from tests.test_authoring_backend import BackendWorld
from tests.test_authoring_transaction import CARLA


class Attribute:
    def __init__(self,name,kind,value,modifiable=True):
        self.id,self.type,self.value,self.is_modifiable=name,kind,str(value),modifiable
        self.recommended_values=[]
    def __str__(self):return self.value
    def as_float(self):return float(self.value)
    def as_int(self):return int(self.value)
    def as_bool(self):return self.value.lower()=="true"
    def as_str(self):return self.value


class Blueprint:
    id="sensor.lidar.ray_cast";tags=["sensor",""]
    def __init__(self):
        self.attributes={name:Attribute(name,kind,value) for name,kind,value in (
            ("sensor_tick","Float",0.),("channels","Int",32),("range","Float",10.),
            ("points_per_second","Int",64000),("rotation_frequency","Float",20.))}
        self.reject=self.clamp=False
    def __iter__(self):return iter(self.attributes.values())
    def set_attribute(self,name,value):
        if self.reject:raise ValueError("native invalid value")
        self.attributes[name].value="1" if self.clamp and name=="range" else value


class CollisionBlueprint:
    id="sensor.other.collision";tags=["sensor"]
    def __iter__(self):return iter(())


def fixture():
    bp=Blueprint();events=[]
    value={"objects":[{"selectedInputs":[{"inputId":"lidar_points"}]}],"sensorConfig":{
        "lidar_points":{"attributes":{"sensor_tick":.05,"channels":32,"range":50.,
            "points_per_second":64000,"rotation_frequency":20.},"mount":{"x":0.,"y":0.,"z":2.}}}}
    value["evaluationSensors"]={"collision":{"contractVersion":"aw-hil.evaluation-sensor-binding/1","source":"carla-native-event",
        "blueprintId":"sensor.other.collision","binding":"per-tested-vehicle","algorithmInput":False}}
    world=NS(get_blueprint_library=lambda:NS(find=lambda identity:CollisionBlueprint() if identity=="sensor.other.collision" else bp))
    return value,world,bp,events


def test_native_preflight_records_effective_attributes_and_does_not_change_frozen_input():
    value,world,bp,_=fixture();original=deepcopy(value)
    result=validate_sensor_configuration(value,world)
    assert result["worldWritten"] is False and value==original
    row=result["sensors"][0]
    assert row["effectiveAttributes"]["sensor_tick"]=="0.05"
    assert row["requestedAttributes"]["range"]==50. and row["manifestSha256"]
    collision=result["sensors"][-1]
    assert collision["blueprintId"]=="sensor.other.collision"
    assert collision["evaluationOnly"] is True and collision["algorithmInput"] is False
    assert collision["selected"] is False and collision["effectiveAttributes"]=={}


@pytest.mark.parametrize("mutation",["missing","substituted","input-leak","invalid-bool","missing-binding"])
def test_collision_evaluation_source_cannot_be_omitted_substituted_or_selected_as_algorithm_input(mutation):
    value,world,bp,_=fixture()
    if mutation=="missing":world.get_blueprint_library=lambda:NS(find=lambda identity:None if identity=="sensor.other.collision" else bp)
    elif mutation=="substituted":world.get_blueprint_library=lambda:NS(find=lambda identity:bp)
    elif mutation=="input-leak":value["evaluationSensors"]["collision"]["algorithmInput"]=True
    elif mutation=="invalid-bool":value["evaluationSensors"]["collision"]["algorithmInput"]=0
    else:value.pop("evaluationSensors")
    with pytest.raises(ValueError):validate_sensor_configuration(value,world)


def test_native_attribute_repr_is_not_mistaken_for_its_typed_value():
    value,world,bp,_=fixture()
    for attr in bp.attributes.values():
        attr.__class__=type("NativeReprAttribute",(Attribute,),{"__str__":lambda self:"ActorAttribute(id="+self.id+",type=float,value="+self.value+")"})
    result=validate_sensor_configuration(value,world)
    assert result["sensors"][0]["effectiveAttributes"]["sensor_tick"]=="0.05"


def test_native_float32_tick_roundtrip_keeps_native_effective_bytes_without_changing_frozen_frequency():
    value,world,bp,_=fixture()
    bp.attributes["sensor_tick"].as_float=lambda:.05000000074505806
    result=validate_sensor_configuration(value,world)
    assert result["sensors"][0]["effectiveAttributes"]["sensor_tick"]=="0.05000000074505806"
    assert result["sensors"][0]["requestedAttributes"]["sensor_tick"]==.05


@pytest.mark.parametrize("mutation",["unknown-attribute","read-only","fractional-int","negative-range","nonfinite",
    "missing-tick","wrong-tick","missing-mount","bad-angle","native-reject","native-clamp"])
def test_bad_or_unsupported_sensor_settings_are_prewrite_rejections(mutation):
    value,world,bp,_=fixture();config=value["sensorConfig"]["lidar_points"]
    if mutation=="unknown-attribute":config["attributes"]["invented"]=1
    elif mutation=="read-only":bp.attributes["range"].is_modifiable=False
    elif mutation=="fractional-int":config["attributes"]["channels"]=1.5
    elif mutation=="negative-range":config["attributes"]["range"]=-1.
    elif mutation=="nonfinite":config["attributes"]["range"]=float("inf")
    elif mutation=="missing-tick":del config["attributes"]["sensor_tick"]
    elif mutation=="wrong-tick":config["attributes"]["sensor_tick"]=.1
    elif mutation=="missing-mount":del config["mount"]
    elif mutation=="bad-angle":config["mount"]["pitchRad"]=4.
    elif mutation=="native-reject":bp.reject=True
    elif mutation=="native-clamp":bp.clamp=True
    with pytest.raises(ValueError):validate_sensor_configuration(value,world)


def test_runtime_sensor_preflight_rejection_precedes_world_claim_archive_or_native_spawn():
    value=exam_plan()
    value["sensorConfig"]={"lidar_points":{"attributes":{"sensor_tick":.05,"range":-1.},"mount":{"x":0.,"y":0.,"z":2.}}}
    world=BackendWorld(value["scenario"]["authoringPlan"],123)
    world.get_map=lambda:NS(name="TownFixture",to_opendrive=lambda:"fixture-road")
    world.get_blueprint_library=lambda:NS(find=lambda identity:CollisionBlueprint() if identity=="sensor.other.collision" else Blueprint())
    events=[]
    gate=NS(claim=lambda run:events.append("claim"))
    archive=Archive();archive.freeze=lambda *args:events.append("freeze")
    runtime=ExamRuntime(world,CARLA,gate,Algorithms(),archive,native_version="1.0")
    with pytest.raises(ValueError,match="outside provider range"):
        runtime.start(value)
    assert events==[] and world.writes==[] and world.spawn_count==0


def test_runtime_hands_immutable_effective_sensor_values_to_worker_instead_of_requested_wire_format():
    from unittest.mock import patch
    value=exam_plan();value["sensorConfig"]={"lidar_points":{"attributes":{"sensor_tick":.05,"range":50.},"mount":{"x":0.,"y":0.,"z":2.}}}
    world=BackendWorld(value["scenario"]["authoringPlan"],123)
    world.get_map=lambda:NS(name="TownFixture",to_opendrive=lambda:"fixture-road")
    world.get_blueprint_library=lambda:NS(find=lambda identity:CollisionBlueprint() if identity=="sensor.other.collision" else Blueprint())
    gate=NS(claim=lambda run:"ticket",release=lambda ticket:None)
    runtime=ExamRuntime(world,CARLA,gate,Algorithms(),Archive(),native_version="1.0")
    with patch("application.runtime.exam_runtime.threading.Thread") as thread:
        thread.return_value.is_alive.return_value=False
        runtime.start(value)
        args=thread.call_args.kwargs["args"]
    assert args[2]["sensors"][0]["effectiveAttributes"]["range"]=="50.0"
    assert args[2]["sensors"][0]["requestedAttributes"]["range"]==50.
    runtime._status["sensorPreflight"]["sensors"][0]["effectiveAttributes"]["range"]="mutated"
    assert args[2]["sensors"][0]["effectiveAttributes"]["range"]=="50.0"
