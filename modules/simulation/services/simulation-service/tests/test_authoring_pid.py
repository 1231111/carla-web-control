"""Pure route-PID protocol tests with an explicit substitute controller."""
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import pytest

from application.runtime.authoring_pid import AuthoringPID, authoring_pid_factory
from application.runtime.execution_kernel import ExecutionError
from application.runtime.pid_baseline import official_pid_parameters, resolve_official_controller
from tests.test_authoring_transaction import CARLA, World, make_plan


def setup():
    plan=make_plan(vehicle=True)
    world=World(plan)
    spec=plan["document"]["actors"][1]
    native=Mock()
    native.run_step.return_value=CARLA.VehicleControl(throttle=.2,brake=0.,steer=.1)
    controller_type=Mock(return_value=native)
    def waypoint(location,**kwargs):
        assert kwargs=={"project_to_road":False}
        return NS(transform=NS(location=deepcopy(location)))
    world.get_map=lambda:NS(get_waypoint=waypoint)
    adapter=AuthoringPID(world,world.ego,spec,controller_type=controller_type,source_sha="a"*64)
    return adapter,world,native,controller_type


def test_parameters_are_the_same_single_source_and_step_neither_applies_nor_ticks():
    adapter,world,native,controller_type=setup()
    assert controller_type.call_args.kwargs==official_pid_parameters()
    before=list(world.writes)
    target={"x":15.,"y":-2.,"z":.5}
    control=adapter.step(world.get_snapshot(),1.,target)
    assert control.throttle==.2 and world.writes==before
    assert native.run_step.call_args.args[0]==3.6
    waypoint=native.run_step.call_args.args[1]
    assert vars(waypoint.transform.location)==target
    assert adapter.evidence()["implementationSha256"]=="a"*64
    assert adapter.evidence()["physicalAccuracyVerified"] is False


def test_another_frame_or_duplicate_call_never_reuses_controller_state():
    adapter,world,native,_=setup()
    snapshot=world.get_snapshot()
    target={"x":15.,"y":-2.,"z":.5}
    adapter.step(snapshot,1.,target)
    with pytest.raises(ExecutionError,match="重复决策"):
        adapter.step(snapshot,1.,target)
    assert native.run_step.call_count==1


@pytest.mark.parametrize("bad", [None,{"x":1.,"y":2.},{"x":float("nan"),"y":2.,"z":0.}])
def test_explicit_route_target_is_required_without_guessing(bad):
    adapter,world,native,_=setup()
    with pytest.raises(ExecutionError,match="目标无效"):
        adapter.step(world.get_snapshot(),1.,bad)
    native.run_step.assert_not_called()


def test_native_lane_projection_cannot_silently_change_authored_route():
    adapter,world,native,_=setup()
    world.get_map=lambda:NS(get_waypoint=lambda *a,**k:NS(transform=NS(location=NS(x=20.,y=-2.,z=.5))))
    with pytest.raises(ExecutionError,match="吸附"):
        adapter.step(world.get_snapshot(),1.,{"x":15.,"y":-2.,"z":.5})
    native.run_step.assert_not_called()


def test_missing_native_route_does_not_fall_back_to_lane_next():
    adapter,world,native,_=setup()
    world.get_map=lambda:NS(get_waypoint=lambda *a,**k:None)
    with pytest.raises(ExecutionError,match="原生车道"):
        adapter.step(world.get_snapshot(),1.,{"x":15.,"y":-2.,"z":.5})
    native.run_step.assert_not_called()


def test_verified_native_adjacent_waypoint_is_passed_by_identity_without_coordinate_reprojection():
    adapter,world,native,_=setup()
    world.get_map=lambda:(_ for _ in ()).throw(AssertionError("native lane target must not be spatially reprojected"))
    waypoint=NS(road_id=7,lane_id=-2,is_junction=False,transform=NS(location=NS(x=15.,y=-2.,z=.5)))
    control=adapter.step_native_waypoint(world.get_snapshot(),1.,waypoint,{"roadId":"7","laneId":-2})
    assert control.throttle==.2 and native.run_step.call_args.args[1] is waypoint


def test_native_waypoint_wrong_lane_is_rejected_without_relaxing_explicit_route_validation():
    adapter,world,native,_=setup()
    waypoint=NS(road_id=7,lane_id=-1,is_junction=False,transform=NS(location=NS(x=15.,y=-2.,z=.5)))
    with pytest.raises(ExecutionError,match="身份"):
        adapter.step_native_waypoint(world.get_snapshot(),1.,waypoint,{"roadId":"7","laneId":-2})
    native.run_step.assert_not_called()


def test_official_controller_cannot_advance_world_or_return_invalid_control():
    adapter,world,native,_=setup()
    native.run_step.side_effect=lambda *args:(setattr(world,"frame",world.frame+1) or CARLA.VehicleControl(throttle=.2,brake=0.,steer=.1))
    with pytest.raises(ExecutionError,match="其他写者"):
        adapter.step(world.get_snapshot(),1.,{"x":15.,"y":-2.,"z":.5})


def test_frozen_target_above_existing_low_speed_envelope_is_explicitly_rejected():
    plan=make_plan(vehicle=True)
    world=World(plan)
    spec=plan["document"]["actors"][1]
    spec["speedMps"]=3.
    with pytest.raises(ExecutionError,match="10千米"):
        AuthoringPID(world,world.ego,spec,controller_type=Mock(),source_sha="a"*64)


def test_factory_reuses_existing_official_source_resolution_helper():
    adapter,world,native,_=setup()
    with patch("application.runtime.authoring_pid.resolve_official_controller",return_value=(Mock(return_value=native),"b"*64)) as resolve:
        factory=authoring_pid_factory("isolated-root")
        actual=factory(world,world.ego,adapter.spec)
    resolve.assert_called_once_with("isolated-root")
    assert actual.evidence()["implementationSha256"]=="b"*64


def test_official_source_resolution_checks_actual_module_path_and_hash(tmp_path):
    from hashlib import sha256
    source=tmp_path/"PythonAPI"/"carla"/"agents"/"navigation"/"controller.py"
    source.parent.mkdir(parents=True)
    raw=b"# isolated controller source identity fixture\n"
    source.write_bytes(raw)
    controller=Mock()
    module=NS(__file__=str(source),VehiclePIDController=controller)
    with patch("application.runtime.pid_baseline.importlib.import_module",return_value=module):
        actual,digest=resolve_official_controller(tmp_path)
    assert actual is controller and digest==sha256(raw).hexdigest()
    module.__file__=str(tmp_path/"wrong-installed-source.py")
    with patch("application.runtime.pid_baseline.importlib.import_module",return_value=module),pytest.raises(ExecutionError,match="configured CARLA"):
        resolve_official_controller(tmp_path)


def test_missing_installed_official_source_is_not_downloaded_or_replaced(tmp_path):
    with patch("application.runtime.pid_baseline.importlib.import_module") as importer,pytest.raises(ExecutionError,match="unavailable"):
        resolve_official_controller(tmp_path)
    importer.assert_not_called()
