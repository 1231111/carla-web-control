"""Targeted Model 3 longitudinal tests on a disposable CARLA 1.0 bench.

No live-world connection, pedal override, velocity injection or trajectory tracking.
The second phase takes a frozen force-vs-speed model, never a reference trace.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import lzma
import math
from pathlib import Path
import uuid

if __package__:
    from . import dynamics_native as native
    from . import vehicle_dynamics as cli
    from .dynamics_steering import physics_hash
else:
    import dynamics_native as native
    import vehicle_dynamics as cli
    from dynamics_steering import physics_hash

check = native.check
BLUEPRINT = "vehicle.tesla.model3"
SPEEDS = (20, 40, 60)
PHYSICS = "d5b64f9d401dda0106dda3c3abf1ff8a4f52cd14aa6d70a7c4915c5cb5822664"
PORT = 27920
ARCHIVE = Path(__file__).resolve().parents[5] / "docs/verification/public-dynamics-2026-12-15/native"
ARCHIVE_INDEX_SHA256 = "c9f7cdf98d866722dbf38ed029ba46bcab69418977a36d539f9a7e60c1dc3bb2"
MAX_BATCH_BYTES = 3_000_000


def utc():
    return datetime.now(timezone.utc).isoformat()


def software():
    return dict(runner=cli.digest(Path(__file__).read_bytes().replace(b"\r\n", b"\n")),
                bench=cli._code_digest(), track=cli.digest(native.TRACK.encode()))


def frozen_index():
    """The original index authenticates both the recorded software and the batch bytes."""
    raw = read_input(ARCHIVE / "index.json")
    check(cli.digest(raw) == ARCHIVE_INDEX_SHA256, "unknown batch index")
    return json.loads(raw)


def read_input(path):
    check(path.is_file() and not path.is_symlink(), "invalid input path")
    with path.open("rb") as stream:
        data = stream.read(MAX_BATCH_BYTES + 1)
    check(len(data) <= MAX_BATCH_BYTES, "invalid input size")
    return data


def frozen_batch(key):
    record = frozen_index()[key]
    path = ARCHIVE / (key + ".json.xz")
    check(not path.is_symlink(), "invalid native archive")
    with lzma.open(path) as stream:
        data = stream.read(MAX_BATCH_BYTES + 1)
    check(len(data) <= MAX_BATCH_BYTES and cli.digest(data) == record["sha256"],
          "tampered native record: " + key)
    return data


def cases(phase):
    if phase == "probe":
        return [dict(speedKph=speed, repeat=1, mode=mode)
                for mode in ("stock", "noEngineBrake", "probe400N") for speed in SPEEDS]
    check(phase == "road", "unknown phase")
    return [dict(speedKph=speed, repeat=r, mode="road") for r in range(1, 4) for speed in SPEEDS]


def force_request(mode, speed, model):
    check(math.isfinite(speed) and 4.1 <= speed <= 18., "outside speed domain")
    if mode in ("stock", "noEngineBrake"):
        return 0.
    if mode == "probe400N":
        return 400.
    check(mode == "road", "unknown resistance mode")
    v = min(speed, 60 / 3.6)
    a, b, c = model["extraForceN"]
    force = a + b * v + c * v ** 2
    x, y, z = model["nativeDeceleration"]
    net = x + y * speed + z * speed ** 2 + force * model["gainMps2PerN"]
    check(math.isfinite(force) and abs(force) <= 200 and .05 <= net <= .30,
          "compensation outside dynamometer envelope")
    return force


def apply_neutral(bench, actor, state, force):
    sdk = bench.sdk
    vel = state.get_velocity()
    norm = math.hypot(vel.x, vel.y)
    check(norm > 1 and vel.x > .99 * norm and actor.is_alive and bench.engine.poll() is None
          and not bench.report["resourceGuard"].get("aborted"), "invalid straight-line state")
    cmd = sdk.VehicleControl(throttle=0., steer=0., brake=0., hand_brake=False,
                             reverse=False, manual_gear_shift=True, gear=0)
    commands = [sdk.command.ApplyVehicleControl(actor.id, cmd)]
    if force:
        # CARLA RPC expects N. Negative resistance offsets excess native drag.
        vector = sdk.Vector3D(x=-force * vel.x / norm, y=-force * vel.y / norm, z=0.)
        commands.append(sdk.command.ApplyForce(actor.id, vector))
    responses = bench.client.apply_batch_sync(commands, False)
    check(len(responses) == len(commands) and not any(r.error for r in responses), "batch rejected")
    snap = bench.advance()
    actual = actor.get_control()
    check(actual.manual_gear_shift and not actual.hand_brake and not actual.reverse
          and actual.brake == actual.throttle == actual.steer == 0, f"invalid control readback: {actual}")
    return dict(confirmedFrame=snap.frame, gear=actual.gear, manual=actual.manual_gear_shift,
                throttle=actual.throttle, brake=actual.brake, steer=actual.steer, forceRequestN=force)


@contextmanager
def engine_brake(bench, actor, row):
    original = actor.get_physics_control()
    initial = original.brake_effect
    check(math.isfinite(initial) and initial > 0, "unexpected engine brake")
    row["brakeEffectBefore"] = initial
    if row["case"]["mode"] == "stock":
        yield
        return

    def set_and_confirm(control, target, key):
        bench.owned()
        actor.apply_physics_control(control)
        observations = row[key] = []
        for _ in range(10):
            bench.control(actor, brake=1., park=True)
            value = actor.get_physics_control().brake_effect
            observations.append(value)
            if len(observations) >= 2 and observations[-2:] == [target, target]:
                return
        raise RuntimeError("engine brake readback mismatch")

    candidate = actor.get_physics_control()
    candidate.brake_effect = 0.
    try:
        set_and_confirm(candidate, 0., "brakeEffectReadback")
        yield
    finally:
        bench.owned()
        for _ in range(200):
            if bench.control(actor, brake=1., park=True)["speedMps"] < .1:
                break
        else:
            raise RuntimeError("unable to park for restoration")
        set_and_confirm(original, initial, "brakeEffectRestore")


class NeutralBench(native.Bench):
    def drive(self, actor, row, plan, reference, active):
        check(reference is None and physics_hash(active) == PHYSICS, "wrong native vehicle configuration")
        with engine_brake(self, actor, row):
            self.coast(actor, row, plan)

    def coast(self, actor, row, plan):
        cfg = actor.get_physics_control()
        row["powertrain"] = {key: getattr(cfg, key) for key in
                             ("brake_effect", "drag_coefficient", "drag_area", "final_ratio")}
        case = row["case"]
        target = case["speedKph"]
        self.prepare_speed(actor, (target + 2.) / 3.6)
        self.owned()
        row["shift"] = []
        for _ in range(10):
            result = apply_neutral(self, actor, self.snap.find(actor.id), 0.)
            row["shift"].append(result)
            if len(row["shift"]) >= 2 and result["gear"] == row["shift"][-2]["gear"] == 0:
                break
        else:
            raise RuntimeError(f"no stable neutral readback: {row['shift']}")
        samples = row["samples"]
        row.update(triggerFrame=self.snap.frame, triggerS=self.snap.timestamp.elapsed_seconds)
        # Preserve the neutral transition. The crossing analysis only uses confirmed neutral frames.
        for i in range(1201):
            state = self.snap.find(actor.id)
            check(state is not None, "lost actor")
            sample = native.kinematics(state, samples[-1] if samples else None)
            check(abs(self.snap.timestamp.elapsed_seconds - row["triggerS"] - i / 20) <= 1e-6
                  and self.snap.frame == row["triggerFrame"] + i, "bad trial clock")
            sample.update(frame=self.snap.frame, tS=i / 20, simulationS=self.snap.timestamp.elapsed_seconds)
            samples.append(sample)
            if case["mode"] in ("noEngineBrake", "probe400N") and i == 80:
                row["eventComplete"] = True
                return
            if case["mode"] in ("stock", "road") and sample["speedMps"] * 3.6 <= target * .8:
                check(i > 2 and samples[1]["speedMps"] * 3.6 >= target, "missing neutral crossing")
                row["eventComplete"] = True
                return
            check(i < 1200 and sample["xM"] < 975, "coastdown exceeded pad or time budget")
            if i and case["mode"] == "road":
                check(sample["speedMps"] < samples[-2]["speedMps"], "coast speed did not decrease")
            force = force_request(case["mode"], sample["speedMps"], plan.get("model"))
            sample.update(apply_neutral(self, actor, state, force))
            check(sample["gear"] == 0, "lost confirmed neutral gear")


def read_model(path, expected, *, require_current=False):
    """Inspect a frozen model. A live bench must require the running software."""
    raw = read_input(path)
    check(cli.digest(raw) == expected, "frozen model digest mismatch")
    model = json.loads(raw)
    if model["software"] != software():
        check(not require_current, "native execution requires current software")
        # A caller-provided digest alone cannot attest to a past release.
        # Derive the original model from the independently pinned road batch.
        index = frozen_index()
        plan = json.loads(frozen_batch("road"))["plan"]
        check(model["software"] == plan["software"] == index["road"]["software"] == index["probe"]["software"]
              and model["probeSha256"] == index["probe"]["sha256"]
              and expected == plan["modelSha256"] and raw == cli.encoded(plan["model"]),
              "unverified historical model identity")
    check(model["physicsSha256"] == PHYSICS
          and model["blueprint"] == BLUEPRINT and model["productionAccepted"] is False, "model identity")
    coeff = model["extraForceN"]
    check(len(coeff) == len(model["nativeDeceleration"]) == 3 and
          all(type(x) in (float, int) and math.isfinite(x) for x in
              (*coeff, *model["nativeDeceleration"], model["gainMps2PerN"]))
          and .00045 < model["gainMps2PerN"] < .00060, "bad model")
    for speed in (4.1, 18.):
        force_request("road", speed, model)
    return model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("probe", "road"))
    parser.add_argument("--carla-root", required=True, type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--model-sha256")
    args = parser.parse_args()
    if (bool(args.model) != (args.phase == "road")) or bool(args.model_sha256) != bool(args.model):
        parser.error("road requires a separately frozen model and SHA-256, probe accepts neither")
    model = read_model(args.model, args.model_sha256, require_current=True) if args.model else None
    plan = dict(blueprintId=BLUEPRINT, profile=None, overrides={}, cases=cases(args.phase),
                software=software(), phase=args.phase, modelSha256=args.model_sha256, model=model)
    args.out.mkdir(exist_ok=False, parents=True)
    run = dict(runId=uuid.uuid4().hex, startedAt=utc(), plan=plan, trials=[], productionAccepted=False,
               frozenSha256=cli.write(args.out / "plan.json", cli.encoded(plan)))
    try:
        with native.isolated(args.carla_root, PORT, run) as world:
            bench = NeutralBench(world.sdk, world.client, world.world, world.engine, world.ports, run)
            bench.set_conditions("dry")
            for i, case in enumerate(plan["cases"]):
                row = dict(case=case, samples=[])
                run["trials"].append(row)
                try:
                    bench.run(row, plan, None)
                finally:
                    print(i, case, len(row["samples"]), row.get("eventComplete"),
                          row.get("parkConfirmed"), row.get("destroyConfirmed"), flush=True)
        run["diagnosticComplete"] = True
    except Exception as exc:
        run.update(error=str(exc), diagnosticComplete=False)
        raise
    finally:
        run.update(endedAt=utc())
        print(cli.write(args.out / "run.json", cli.encoded(run)), flush=True)


if __name__ == "__main__":
    main()
