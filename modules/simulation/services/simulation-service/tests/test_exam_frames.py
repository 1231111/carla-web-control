"""The exact-frame boundary must never silently substitute a stale measurement."""
from types import SimpleNamespace as NS
from array import array
import hashlib
import math
import pytest

from application.runtime.exam_frames import NativeFrameCapture, FrameUnavailable, relative_pose, enu_pose, _rotation


def vector(x=0,y=0,z=0): return NS(x=x,y=y,z=z)
def transform(x=0,y=0,z=0,yaw=0): return NS(location=vector(x,y,z),rotation=NS(roll=0,pitch=0,yaw=yaw))


class Sensor:
    id=9; type_id="sensor.lidar.ray_cast"; parent=NS(id=1); attributes={}
    def listen(self,callback): self.callback=callback
    def stop(self): self.stopped=True


def fixture(frame=7):
    ego=NS(id=1)
    native=NS(get_transform=lambda:transform(2,3),get_velocity=lambda:vector(1,-2))
    snapshot=NS(frame=frame,timestamp=NS(elapsed_seconds=.35),find=lambda i:native if i==1 else None)
    world=NS(get_snapshot=lambda:snapshot,get_actors=lambda:[])
    blobs=[]
    def sink(run,vehicle,f,key,payload,meta):
        blobs.append(payload)
        return {"uri":"artifact://run/blobs/"+hashlib.sha256(payload).hexdigest(),"sha256":hashlib.sha256(payload).hexdigest(),"bytes":len(payload),"encoding":meta["encoding"]}
    sensor=Sensor(); capture=NativeFrameCapture("run","ego",ego,{"lidar_points":sensor},sink)
    capture.start()
    return capture,sensor,world,snapshot,blobs


def test_exact_lidar_frame_converts_left_axis_and_archives_bytes_before_distribution():
    capture,sensor,world,snapshot,blobs=fixture()
    sensor.callback(NS(frame=7,timestamp=.35,raw_data=array("f",[1,2,3,.4]).tobytes(),transform=transform(3,3,2)))
    inputs,truth=capture.collect(world,snapshot,{"lidar_points","ego_state"})
    values=array("f"); values.frombytes(blobs[0])
    assert list(values)[:3]==[1,-2,3]
    assert inputs["lidar_points"]["extrinsics"]["position"]=={"x":1.,"y":0.,"z":2.}
    assert inputs["ego_state"]["data"]["position"]["y"]==-3
    assert not truth["coverage"]["collision"]["complete"]
    assert truth["coverage"]["collision"]["receipt"]["missingSources"] == ["carla-collision:missing"]
    assert "groundTruth" not in inputs
    with pytest.raises(FrameUnavailable,match="repeated"): capture.collect(world,snapshot,{"lidar_points"})
    capture.close(); assert sensor.stopped


def test_stale_callback_and_foreign_tick_are_not_evidence():
    capture,sensor,world,snapshot,_=fixture()
    sensor.callback(NS(frame=6,timestamp=.30,raw_data=b"",transform=transform()))
    with pytest.raises(FrameUnavailable,match="missing exact"): capture.collect(world,snapshot,{"lidar_points"},timeout=.001)
    world.get_snapshot=lambda:NS(frame=8)
    with pytest.raises(FrameUnavailable,match="advanced"): capture.collect(world,snapshot,set())


def test_native_collision_late_callback_is_preserved_in_versioned_next_frame_receipt():
    capture, _, world, snapshot, _ = fixture()
    capture.close()
    collision = Sensor(); collision.id = 47; collision.type_id = "sensor.other.collision"
    capture = NativeFrameCapture("run", "ego", NS(id=1), {"collision": collision}, lambda *args: None)
    capture.start()
    _, first = capture.collect(world, snapshot, set())
    collision.callback(NS(frame=7, timestamp=.35, other_actor=NS(id=12), normal_impulse=vector(1,2,0)))
    snapshot.frame = 8; snapshot.timestamp.elapsed_seconds = .4
    _, second = capture.collect(world, snapshot, set())
    receipt = second["coverage"]["collision"]["receipt"]
    assert first["collisions"] == second["collisions"] == []
    assert receipt["anomalies"][0]["kind"] == "late"
    assert receipt["anomalies"][0]["event"]["otherActorId"] == "12"
    assert receipt["sources"][0]["sequenceThrough"] == 1 and receipt["complete"] is False


def test_collision_sensor_is_evaluation_only_with_exact_run_vehicle_frame_and_native_parent():
    _, _, world, snapshot, _ = fixture()
    collision=Sensor();collision.id=47;collision.type_id="sensor.other.collision"
    capture=NativeFrameCapture("run-collision","controlled-1",NS(id=1),{"collision":collision},lambda *args:None)
    capture.start()
    collision.callback(NS(frame=7,timestamp=.35,other_actor=NS(id=12),normal_impulse=vector(1,2,0)))
    inputs,truth=capture.collect(world,snapshot,{"ego_state"})
    assert set(inputs)=={"ego_state"} and "collision" not in inputs
    receipt=truth["coverage"]["collision"]["receipt"]
    assert receipt["runId"]=="run-collision" and receipt["vehicleId"]=="controlled-1" and receipt["frameId"]==7
    assert receipt["expectedSources"]==["carla-collision:47"] and receipt["sources"][0]["sensorId"]==47
    assert receipt["complete"] is False and receipt["sources"][0]["completionProof"] is None
    assert truth["collisions"][0]["actorId"]=="1" and truth["collisions"][0]["frameId"]==7
    capture.close();assert collision.stopped


@pytest.mark.parametrize("fault",["wrong-parent","wrong-blueprint"])
def test_collision_capture_rejects_foreign_parent_or_substituted_blueprint(fault):
    sensor=Sensor();sensor.type_id="sensor.other.collision"
    if fault=="wrong-parent":sensor.parent=NS(id=999)
    else:sensor.type_id="sensor.other.imu"
    capture=NativeFrameCapture("run","ego",NS(id=1),{"collision":sensor},lambda *args:None)
    with pytest.raises(FrameUnavailable,match="type or parent"):capture.start()


def test_capture_uses_frozen_collision_source_and_native_snapshot_obb_coverage():
    ego = NS(id=1, bounding_box=NS(location=vector(), extent=vector(1, 1, 1),
                                  rotation=NS(pitch=0, yaw=0, roll=0)))
    participant = NS(id=2, type_id="vehicle.other", attributes={"base_type": ""},
                     parent=None,
                     bounding_box=NS(location=vector(), extent=vector(1, 1, 1),
                                     rotation=NS(pitch=0, yaw=0, roll=0)))
    native_ego = NS(id=1, get_transform=lambda: transform(), get_velocity=lambda: vector())
    native_participant = NS(id=2, get_transform=lambda: transform(x=1.5), get_velocity=lambda: vector())
    snapshot = NS(frame=7, timestamp=NS(elapsed_seconds=.35),
                  find=lambda identity: native_ego if identity == 1 else native_participant if identity == 2 else None)
    world = NS(id=17, get_snapshot=lambda: snapshot, get_actors=lambda: [participant])
    sensor = Sensor(); sensor.id = 47; sensor.type_id = "sensor.other.collision"; sensor.parent = ego
    capture = NativeFrameCapture("run", "ego", ego, {"collision": sensor}, lambda *args: None,
        expected_collision_source_id="carla-collision:47",
        geometry_participants=[{"actorId": "lead", "sourceId": "geometry:ego:lead", "actor": participant}])
    capture.start()
    _, truth = capture.collect(world, snapshot, set())
    geometry = truth["coverage"]["geometry"]
    assert geometry["complete"] is True and geometry["overlaps"][0]["overlap"] is True
    assert geometry["overlaps"][0]["participantActorId"] == "lead"
    assert truth["ego"]["dimensions"] == {"x": 2., "y": 2., "z": 2.}
    assert truth["coverage"]["collision"]["receipt"]["expectedSources"] == ["carla-collision:47"]
    capture.close()


def test_capture_uses_logical_frozen_collision_source_independent_of_sensor_runtime_id():
    sensor = Sensor(); sensor.id = 47; sensor.type_id = "sensor.other.collision"
    capture = NativeFrameCapture("run", "ego", NS(id=1), {"collision": sensor}, lambda *args: None,
        expected_collision_source_id="collision:ego")
    assert capture._collision_observations.source_id == "collision:ego"


def test_world_advance_during_native_truth_readback_rejects_the_entire_observation():
    capture,_,world,snapshot,_=fixture()
    checks=0
    def current_snapshot():
        nonlocal checks
        checks+=1
        return snapshot if checks==1 else NS(frame=snapshot.frame+1)
    world.get_snapshot=current_snapshot
    with pytest.raises(FrameUnavailable,match="crossed a frame boundary"):
        capture.collect(world,snapshot,{"ego_state"})


def test_relative_extrinsics_are_body_relative_under_rotation():
    body={"position":{"x":0.,"y":0.,"z":0.},"orientation":{"roll":0.,"pitch":0.,"yaw":math.pi/2}}
    sensor={"position":{"x":0.,"y":2.,"z":1.},"orientation":dict(body["orientation"])}
    pose=relative_pose(sensor,body)
    assert pose["position"]["x"]==pytest.approx(2)
    assert pose["position"]["y"]==pytest.approx(0,abs=1e-6)
    assert pose["orientation"]["yaw"]==pytest.approx(0)


@pytest.mark.parametrize("angles", [(0., 25., 0.), (30., 0., 0.), (23., -17., 71.), (-44., 32., -129.)])
def test_enu_orientation_matrix_is_exact_native_reflection_srs(angles):
    roll, pitch, yaw = (math.radians(angle) for angle in angles)
    cr, sr, cp, sp, cy, sy = math.cos(roll), math.sin(roll), math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw)
    # CARLA Transform.get_matrix rotation, expressed directly from its native
    # pitch-up/right-handed-roll and clockwise-positive-yaw conventions.
    native = ((cp*cy, cy*sp*sr-sy*cr, -cy*sp*cr-sy*sr),
              (cp*sy, sy*sp*sr+cy*cr, -sy*sp*cr+cy*sr),
              (sp, -cp*sr, cp*cr))
    reflection = (1., -1., 1.)
    expected = [[reflection[i]*native[i][j]*reflection[j] for j in range(3)] for i in range(3)]
    value = transform()
    value.rotation = NS(roll=angles[0], pitch=angles[1], yaw=angles[2])
    converted = _rotation(enu_pose(value))
    for i in range(3):
        for j in range(3):
            assert converted[i][j] == pytest.approx(expected[i][j], abs=1e-12)


def test_imu_polar_acceleration_axial_gyro_and_mount_rotate_into_body_coordinates():
    capture, _, world, snapshot, _ = fixture()
    imu = Sensor(); imu.id = 10; imu.type_id = "sensor.other.imu"
    capture.close()
    capture = NativeFrameCapture("run", "ego", NS(id=1), {"imu": imu}, lambda *args: None)
    capture.start()
    mount = transform(2, 3, 0, yaw=-90.)
    # Input is CARLA right-positive sensor Y. Acceleration is a polar vector;
    # gyroscope is axial, hence opposite reflection signs (-x,+y,-z).
    imu.callback(NS(frame=7, timestamp=.35, accelerometer=vector(1,2,3),
                    gyroscope=vector(1,2,3), compass=math.pi/2, transform=mount))
    inputs, _ = capture.collect(world, snapshot, {"imu"})
    result = inputs["imu"]["data"]
    assert result["accelerometer"] == pytest.approx({"x": 2., "y": 1., "z": 3.})
    assert result["gyroscope"] == pytest.approx({"x": -2., "y": -1., "z": -3.})
    assert result["compassRad"] == pytest.approx(math.pi/2)
