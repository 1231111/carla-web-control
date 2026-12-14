"""Disposable, local CARLA 1.0 dynamics bench. Never attaches to an existing simulator."""
from __future__ import annotations

from contextlib import contextmanager
from importlib.metadata import version
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread

if __package__:
    from . import verify_world_dynamics as host
    from .dynamics_physics import applied_physics
    from .dynamics_protocol import Inputs, LATERAL
    from .dynamics_steering import diagnostic_gain
    from .vehicle_physics_profile import axle_span
else:
    import verify_world_dynamics as host
    from dynamics_physics import applied_physics
    from dynamics_protocol import Inputs, LATERAL
    from dynamics_steering import diagnostic_gain
    from vehicle_physics_profile import axle_span

DT = host.DT
LIVE = (2000, 8000, 8001, 5173)
TRACK = """<?xml version="1.0" encoding="UTF-8"?>
<OpenDRIVE>
  <header revMajor="1" revMinor="4" name="AW-HIL isolated dynamics pad" version="1.00"
          date="2026-12-14" north="100" south="-100" east="1200" west="0"/>
  <road name="Test pad" length="1200" id="7" junction="-1">
    <type s="0" type="rural"><speed max="80" unit="km/h"/></type>
    <planView><geometry s="0" x="0" y="0" hdg="0" length="1200"><line/></geometry></planView>
    <elevationProfile><elevation s="0" a="0" b="0" c="0" d="0"/></elevationProfile>
    <lanes><laneSection s="0">
      <left><lane id="1" type="driving" level="false"><width sOffset="0" a="100" b="0" c="0" d="0"/></lane></left>
      <center><lane id="0" type="none" level="false"/></center>
      <right><lane id="-1" type="driving" level="false"><width sOffset="0" a="100" b="0" c="0" d="0"/></lane></right>
    </laneSection></lanes>
  </road>
</OpenDRIVE>"""


def check(value, message):
    if not value:
        raise RuntimeError(message)


class InsufficientMemory(RuntimeError):
    """No engine was launched."""


def preflight(report):
    memory = host.available_memory()
    report["preflight"] = {**memory, "minPhysicalGiB": 8, "minCommitGiB": 10}
    if memory["physicalBytes"] < 8 * 2**30 or memory["commitAvailableBytes"] < 10 * 2**30:
        raise InsufficientMemory("可用物理内存或提交额度不足，未启动隔离引擎")


def guard_owner(engine, ports):
    check(engine.poll() is None and host.listener_pids(ports) == {p: {engine.pid} for p in ports},
          "试验引擎进程或监听归属已改变")


@contextmanager
def isolated(root, port, report):
    check(sys.platform == "win32" and version("carla") == "1.0", "需要 Windows CARLA 1.0 SDK")
    import carla
    root = Path(root).resolve(strict=True)
    game = root / "CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe"
    check(game.is_file(), "缺少 CARLA 1.0 Shipping 可执行程序")
    ports = tuple(range(host.isolated_port(port), port + 3))
    before = host.listener_pids(LIVE)
    report.update(ports=ports, rendering="NullRHI", listenersBefore={p: sorted(v) for p, v in before.items()})
    host.require_available(ports)
    try:
        preflight(report)
    except InsufficientMemory:
        report.update(liveListenersUnchanged=host.listener_pids(LIVE) == before,
                      portsReleased=not any(host.listener_pids(ports).values()))
        check(report["liveListenersUnchanged"] and report["portsReleased"], "预检期间端口归属变化")
        raise
    with TemporaryDirectory(prefix="awhil-dynamics-", ignore_cleanup_errors=True) as folder:
        with (Path(folder) / "engine.log").open("xb") as log:
            engine = subprocess.Popen(
                [str(game), "CarlaUnreal", "-NullRHI", "-nosound", "-unattended", "-SaveToUserDir",
                 f"-UserDir={folder}", f"-carla-rpc-port={port}", f"-carla-streaming-port={port+1}",
                 f"-carla-secondary-port={port+2}"], cwd=root, stdin=subprocess.DEVNULL, stdout=log,
                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        report["enginePid"] = engine.pid
        report.setdefault("resourceGuard", {})
        stop = Event()
        guard = Thread(target=host.observe_resources, args=(engine, stop, before[2000], report), daemon=True)
        try:
            guard.start()
            client, initial, ver = host.wait_for_child(carla, engine, ports, 80, client_workers=4)
            check(ver == "1.0", "隔离服务端非 1.0")
            client.set_timeout(30.)
            guard_owner(engine, ports)
            cfg = initial.get_settings()
            cfg.no_rendering_mode = True
            initial.apply_settings(cfg)
            params = carla.OpendriveGenerationParameters(wall_height=0., enable_mesh_visibility=False,
                                                         enable_pedestrian_navigation=False)
            world = client.generate_opendrive_world(TRACK, params, reset_settings=False)
            guard_owner(engine, ports)
            check(world.id != initial.id and client.get_world().id == world.id, "隔离地图身份异常")
            cfg = world.get_settings()
            cfg.synchronous_mode, cfg.fixed_delta_seconds, cfg.no_rendering_mode = True, DT, True
            cfg.substepping, cfg.max_substep_delta_time, cfg.max_substeps = True, .01, 10
            world.apply_settings(cfg)
            read = world.get_settings()
            check(read.synchronous_mode and read.no_rendering_mode and read.substepping
                  and math.isclose(read.fixed_delta_seconds, DT, abs_tol=1e-7)
                  and read.max_substeps == 10 and abs(read.max_substep_delta_time - .01) <= 1e-7
                  and read.max_substeps * read.max_substep_delta_time >= DT, "物理时钟设置不一致")
            report.update(engineVersion=ver, worldId=str(world.id), map=world.get_map().name,
                          maxSubsteps=read.max_substeps, maxSubstepDeltaTime=read.max_substep_delta_time)
            yield Bench(carla, client, world, engine, ports, report)
            guard_owner(engine, ports)
            check(not report["resourceGuard"].get("aborted"), "资源保护中止")
        finally:
            stop.set()
            if guard.ident is not None:
                guard.join(8.)
            if engine.poll() is None:
                engine.terminate()
                engine.wait(timeout=15)
            report["portsReleased"] = not any(host.listener_pids(ports).values())
            report["liveListenersUnchanged"] = host.listener_pids(LIVE) == before
            check(report["portsReleased"] and report["liveListenersUnchanged"], "试验清理或现场归属检查失败")


def kinematics(state, previous):
    tf = state.get_transform()
    loc, yaw = tf.location, math.radians(tf.rotation.yaw)
    vel, accel, angular = state.get_velocity(), state.get_acceleration(), state.get_angular_velocity()
    c, s = math.cos(yaw), math.sin(yaw)
    longitudinal, transverse = vel.x * c + vel.y * s, -vel.x * s + vel.y * c
    speed = math.hypot(vel.x, vel.y, vel.z)
    distance = 0. if previous is None else previous["distanceM"] + math.dist(
        (loc.x, loc.y, loc.z), (previous["xM"], previous["yM"], previous["zM"]))
    values = dict(speedMps=speed, xM=loc.x, yM=loc.y, zM=loc.z, yawDeg=tf.rotation.yaw,
                  yawRateDegS=angular.z, accelMps2=accel.x * c + accel.y * s,
                  lateralAccelMps2=-accel.x * s + accel.y * c, distanceM=distance)
    check(all(math.isfinite(v) for v in values.values()), "原生车辆遥测有非有限值")
    check(5 < loc.x < 1195 and abs(loc.y) < 95 and abs(loc.z) < 3 and speed <= 35.,
          "车辆超出隔离试验范围")
    # Neither the actor reference point nor COMNudge establishes a calibrated CG.
    values.update(originSlipDeg=math.degrees(math.atan2(transverse, longitudinal))
                  if abs(longitudinal) >= 1. else None, sideslipDeg=None, brakePressureKPa=None)
    return values


def completed(case, rows):
    last, kind = rows[-1], case["maneuver"]
    target = case["speedKph"] / 3.6
    if kind == "acceleration":
        return last["speedMps"] >= target
    if kind == "coast":
        return last["speedMps"] <= .8 * target
    if kind in LATERAL:
        return last["tS"] >= case["releaseS"] + 2
    return len(rows) >= 11 and all(row["speedMps"] < .1 for row in rows[-11:])


class Bench:
    def __init__(self, sdk, client, world, engine, ports, report):
        self.sdk, self.client, self.world, self.engine = sdk, client, world, engine
        self.ports, self.report = ports, report
        self.snap = world.get_snapshot()

    def owned(self):
        guard_owner(self.engine, self.ports)
        check(not self.report["resourceGuard"].get("aborted")
              and self.client.get_world().id == self.world.id and self.world.get_settings().synchronous_mode,
              "试验世界或时钟已变更")

    def set_conditions(self, surface):
        """Weather is observable. A wetness value cannot attest the contact material."""
        self.owned()
        check(len(self.world.get_actors().filter("vehicle.*")) == 0, "隔离试验场存在其他车辆")
        weather = self.world.get_weather()
        target = dict(wetness=100. if surface == "wet" else 0., precipitation=0.,
                      precipitation_deposits=0., sun_altitude_angle=60., fog_density=0.)
        for field, value in target.items():
            setattr(weather, field, value)
        self.world.set_weather(weather)
        self.advance()
        read = self.world.get_weather()
        observed = {field: getattr(read, field) for field in target}
        check(all(math.isfinite(v) for v in observed.values()), "天气参数无效")
        self.report.update(weatherRequested=target, weatherReadback=observed, roadPhysicsVerified=False)
        check(all(abs(observed[k] - v) <= 1e-5 for k, v in target.items()), "天气回读不一致")

    def advance(self):
        check(self.engine.poll() is None and not self.report["resourceGuard"].get("aborted"), "隔离进程已停止")
        frame = self.world.tick(5.)
        current = self.world.get_snapshot()
        delta = current.timestamp.elapsed_seconds - self.snap.timestamp.elapsed_seconds
        check(frame == current.frame == self.snap.frame + 1 and abs(delta - DT) <= 1e-6,
              "仿真帧号或时钟不连续")
        self.snap = current
        return current

    def control(self, actor, throttle=0., brake=0., steer=0., park=False):
        check(self.engine.poll() is None and not self.report["resourceGuard"].get("aborted")
              and actor.is_alive, "失去隔离车辆")
        cmd = self.sdk.VehicleControl(throttle=throttle, brake=brake, steer=steer, hand_brake=park)
        replies = self.client.apply_batch_sync([self.sdk.command.ApplyVehicleControl(actor.id, cmd)], False)
        check(len(replies) == 1 and not replies[0].error, "控制下发被拒绝")
        snap = self.advance()
        actual = actor.get_control()
        check(not actual.reverse and actual.hand_brake == park and
              all(abs(getattr(actual, key) - value) < 1e-5
                  for key, value in (("brake", brake), ("steer", steer), ("throttle", throttle))),
              "原生控制回读不一致")
        state = snap.find(actor.id)
        check(state is not None, "快照中没有当前车辆")
        return dict(kinematics(state, None), confirmedThrottle=actual.throttle,
                    confirmedBrake=actual.brake, confirmedSteer=actual.steer)

    def prepare_speed(self, actor, target):
        # Accelerate on the test pad, never teleport or inject a target velocity.
        row = self.control(actor)
        if not target:
            check(row["speedMps"] <= .5 / 3.6, "起步前未静止")
            return
        integral = 0.
        for _ in range(600):
            error = target - row["speedMps"]
            if abs(error) <= .5 / 3.6:
                return
            if abs(error) < 1.:
                integral = min(.50, max(0., integral + .25 * error * DT))
            row = self.control(actor, throttle=min(.85, .19 + error * .32 + integral) if error > 0 else 0.,
                               brake=min(.2, max(0., -.08 * error)))
        raise RuntimeError("预加速未在 30 秒内达到初速容差")

    def drive(self, actor, row, plan, reference, active):
        case, samples = row["case"], row["samples"]
        centers = [(w.location.x, w.location.y, w.location.z) for w in actor.get_physics_control().wheels]
        span = axle_span(centers)
        angle = max(w["maxSteerAngleDeg"] for w in active["wheels"] if w["steeringEnabled"])
        gain = diagnostic_gain(plan, case, active, reference)
        inputs = Inputs(case, plan["actuators"], span, angle, reference, gain=gain)
        self.prepare_speed(actor, 0. if case["maneuver"] == "acceleration" else case["speedKph"] / 3.6)
        row.update(wheelbaseEstimateM=span, steeringAmplitude=inputs.amplitude, diagnosticSteeringGain=gain,
                   triggerFrame=self.snap.frame,
                   triggerSimulationS=self.snap.timestamp.elapsed_seconds,
                   inputSource="measured-replay" if reference else "diagnostic")
        wheels = self.sdk.VehicleWheelLocation
        for i in range(1201):
            state = self.snap.find(actor.id)
            check(state is not None, "试验车辆丢失")
            sample = kinematics(state, samples[-1] if samples else None)
            left, right = (actor.get_wheel_steer_angle(w) for w in (wheels.FL_Wheel, wheels.FR_Wheel))
            check(all(math.isfinite(v) for v in (left, right)), "前轮角无效")
            t = i / 20
            check(abs(self.snap.timestamp.elapsed_seconds - row["triggerSimulationS"] - t) <= 1e-6,
                  "相对触发时刻的累计仿真偏差超过 1 µs")
            sample.update(frame=self.snap.frame, tS=t, simulationS=self.snap.timestamp.elapsed_seconds,
                          frontLeftDeg=left, frontRightDeg=right, roadWheelDeg=(left + right) / 2)
            samples.append(sample)
            if completed(case, samples):
                row["eventComplete"] = True
                return
            check(i < 1200, "工况超过 60 仿真秒仍未完成")
            output = inputs.step(t, sample["speedMps"])
            sample.update(output)
            actual = self.control(actor, output["appliedThrottle"], output["appliedBrake"], output["appliedSteer"])
            sample.update({k: actual[k] for k in ("confirmedThrottle", "confirmedBrake", "confirmedSteer")},
                          commandConfirmedFrame=self.snap.frame)

    def run(self, row, plan, reference):
        self.owned()
        blueprint = self.world.get_blueprint_library().find(plan["blueprintId"])
        start = self.world.get_map().get_waypoint_xodr(7, -1, 20.)
        check(start is not None, "未找到隔离试验场起点")
        transform = start.transform
        transform.location.y = .5
        transform.location.z += .45
        actor = self.world.spawn_actor(blueprint, transform)
        row.update(actorId=actor.id, physics={}, eventComplete=False)
        try:
            actor.set_simulate_physics(True)
            for _ in range(24):
                self.control(actor, brake=1., park=True)
            with applied_physics(actor, plan["profile"], plan["overrides"], self.advance, row["physics"]) as active:
                try:
                    self.drive(actor, row, plan, reference, active)
                finally:
                    # Cleanup bypasses the diagnostic actuator model.
                    self.owned()
                    for _ in range(200):
                        if self.control(actor, brake=1., park=True)["speedMps"] < .1:
                            row["parkConfirmed"] = True
                            break
                    check(row.get("parkConfirmed"), "无法确认停车")
        finally:
            self.owned()
            row["destroyConfirmed"] = actor.is_alive and actor.destroy()
            check(row["destroyConfirmed"], "试验车辆清理未确认")
