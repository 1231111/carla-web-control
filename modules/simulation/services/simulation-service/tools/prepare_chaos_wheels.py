"""Stage a local, source-locked overlay for an isolated CARLA + Unreal build.

Only reads source trees. No generated vendor sources belong in the application repo.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


SOURCE = Path(__file__).resolve().parents[1] / "engine" / "chaos"
REVISION = "3ea166118d2c3c094b13b15c5b7a66a9a279998d"
CARLA = "Unreal/CarlaUnreal/Plugins/Carla/Source/Carla/Vehicle/"
PLUGIN = "Engine/Plugins/Experimental/ChaosVehiclesPlugin/Source/ChaosVehicles/"
CORE = "Engine/Source/Runtime/Experimental/ChaosVehicles/ChaosVehiclesCore/"
ACTOR = CARLA + "CarlaWheeledVehicle.cpp"
ASYNC = PLUGIN + "Private/ChaosVehicleManagerAsyncCallback.cpp"
SIM = PLUGIN + "Private/ChaosWheeledVehicleMovementComponent.cpp"
# SHA-256 recorded by the Win64 Shipping PDB, modules 596 and 598.
UE_PINS = {
    ASYNC: "798e6b4b8be1721d947d800a75592624d77594353f6876110e790a6bfdb7d968",
    SIM: "32f147ebff4fa004b046ffaa40a8ad99ebef4017e01f4bfff55343cc13fa4cf7",
    PLUGIN + "Public/ChaosVehicleManagerAsyncCallback.h":
        "1043645e766c1398baea5d480bee61c2aa83f3208f9eb4fde0036fd4e46662b0",
    PLUGIN + "Public/ChaosWheeledVehicleMovementComponent.h":
        "c893eb27afe6a80a661a4519f55849ba539b170202964810c8a51a09265a6301",
    PLUGIN + "Public/ChaosVehicleMovementComponent.h":
        "5d502e42b25d47e2162593daf94122360358a1e2aa33e492d855590742400c48",
    PLUGIN + "Private/ChaosVehicleMovementComponent.cpp":
        "2d36f4a7801fe24ea2520ca8d999725dc7a4518bf655c8869513d9556b0d6af3",
    CORE + "Public/WheelSystem.h": "63b5f9d8b6478f276367d2410085c9222c67d51b12a69a75b24c1f89d7f4e62d",
    CORE + "Private/WheelSystem.cpp": "a7af61ae5f8d7cca08abd33dcd94e58b5e75ba8b047130477003f3f738be5562",
}
CARLA_PIN = "5fc14de64e290c26b00db24b90754c584be03670ee6042c3dcf69c9f3ec730ee"


def _head(root):
    sha = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True,
                                  timeout=10, stderr=subprocess.PIPE).strip()
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("expected a Git source checkout")
    return sha


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _pinned(path, expected):
    raw = path.read_bytes()
    lf = raw.replace(b"\r\n", b"\n")
    if expected not in {_sha(raw), _sha(lf), _sha(lf.replace(b"\n", b"\r\n"))}:
        raise ValueError(f"{path.name}: source fingerprint mismatch")
    return lf.decode("utf-8")


def _once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"missing or ambiguous anchor: {old}")
    return text.replace(old, new)


def _actor(text):
    anchor = "#include <util/ue-header-guard-end.h>"
    text = _once(text, anchor, anchor + '\n#include "AwHilCarlaCapture.inl"')
    tick = "  Super::TickActor(DeltaTime, TickType, ThisTickFunction);"
    text = _once(text, tick, tick + "\n  AwHil::GameCapture().Tick(this, GetChaosWheeledVehicleMovementComponent());")
    end = "  Super::EndPlay(EndPlayReason);"
    return _once(text, end, "  AwHil::GameCapture().End(this);\n" + end)


def _engine(text, *, callback):
    # Keep Unreal's matching header first. Inject the include after that header.
    header = "ChaosVehicleManagerAsyncCallback" if callback else "ChaosWheeledVehicleMovementComponent"
    own = f'#include "{header}.h"'
    text = _once(text, own, own + '\n#include "AwHilWheelBridge.h"')
    if callback:
        pattern = r"\bFChaosVehicleAsyncInput::Simulate\s*\(([^;{}]*)\)\s*const\s*\{"
        found = list(re.finditer(pattern, text))
        if len(found) != 1 or not all(re.search(r"\b" + param + r"\b", found[0][1])
                                      for param in ("TotalSeconds", "DeltaSeconds")):
            raise ValueError("unsupported physics clock signature")
        pos = found[0].end()
        return (text[:pos] + "\n\tAwHil::PhysicsScope AwHilStep(Vehicle, TotalSeconds, DeltaSeconds);"
                + text[pos:])

    signature = r"\bUChaosWheeledVehicleSimulation::ApplyWheelFrictionForces\s*\([^;{}]*\)\s*\{"
    found = list(re.finditer(signature, text))
    if len(found) != 1:
        raise ValueError("unsupported friction method")
    start = found[0].end()
    end = re.search(r"(?m)^}", text[start:])
    if not end:
        raise ValueError("unrecognized friction method boundary")
    stop = start + end.start()
    body = text[start:stop]
    calls = r"(?m)^([ \t]*)PWheel\s*\.\s*Simulate\s*\(\s*DeltaTime\s*\)\s*;"
    # Both contact and airborne branches must be covered, without changing control flow.
    def hook(match):
        indent = match[1]
        return (indent + "{\n" + indent + "\tPWheel.Simulate(DeltaTime);\n" + indent +
                "\tAwHil::PhysicsScope::AfterWheel(WheelIdx, DeltaTime, PWheel, WheelState.TraceResult);\n"
                + indent + "}")
    modified, count = re.subn(calls, hook, body)
    if not count or count != len(re.findall(r"\bPWheel\s*\.\s*Simulate\s*\(", body)):
        raise ValueError("incomplete wheel simulation hooks")
    return text[:start] + modified + text[stop:]


def _encode(source, old):
    if b"\r\n" in old.read_bytes():
        source = source.replace("\n", "\r\n")
    return source.encode("utf-8")


def prepare(carla, unreal, out):
    if _head(carla) != REVISION:
        raise ValueError("CARLA revision differs from the supported Shipping release")
    vehicle = _actor(_pinned(carla / ACTOR, CARLA_PIN))
    result = {"carlaCommit": REVISION, "actorHookPrepared": True,
              "engineBuilt": False, "physicsVerified": False}
    if not unreal:
        return {**result, "status": "blocked", "reason": "missing Unreal source checkout"}
    version = json.loads((unreal / "Engine/Build/Build.version").read_text(encoding="utf-8-sig"))
    if (version["MajorVersion"], version["MinorVersion"]) != (5, 8):
        raise ValueError("expected Unreal Engine 5.8")
    ue_head = _head(unreal)
    tree = {key: _pinned(unreal / key, sha) for key, sha in UE_PINS.items()}
    files = {"carla/" + ACTOR: _encode(vehicle, carla / ACTOR),
             "unreal/" + ASYNC: _encode(_engine(tree[ASYNC], callback=True), unreal / ASYNC),
             "unreal/" + SIM: _encode(_engine(tree[SIM], callback=False), unreal / SIM)}
    for root, prefix, name in (
        (carla, CARLA, "AwHilCarlaCapture.inl"),
        (carla, CARLA, "AwHilWheelJson.h"),
        (unreal, PLUGIN + "Public/", "AwHilWheelCore.h"),
        (unreal, PLUGIN + "Public/", "AwHilWheelBridge.h"),
        (unreal, PLUGIN + "Private/", "AwHilWheelBridge.cpp"),
    ):
        if (root / prefix / name).exists():
            raise ValueError(f"existing overlay file {name}")
        files[("carla/" if root == carla else "unreal/") + prefix + name] = (SOURCE / name).read_bytes()
    result.update(status="prepared" if out else "source-check-only", unrealCommit=ue_head,
                  sourceFingerprints=UE_PINS, overlaySha256={key: _sha(value) for key, value in files.items()})
    if out:
        out = out.resolve()
        if out.exists() or any(out.is_relative_to(base.resolve()) for base in
                               (carla, unreal, SOURCE.parents[5])):
            raise ValueError("use a new directory outside the source trees and platform repository")
        with tempfile.TemporaryDirectory(dir=out.parent) as staging:
            folder = Path(staging) / "wheel-overlay"
            for key, data in files.items():
                path = folder / key
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            (folder / "manifest.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            folder.rename(out)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--carla", type=Path, required=True)
    parser.add_argument("--unreal", type=Path)
    parser.add_argument("--out", type=Path, help="new private overlay directory, not a source checkout")
    args = parser.parse_args(argv)
    try:
        result = prepare(args.carla, args.unreal, args.out)
        print(json.dumps(result))
        return 2 if result["status"] == "blocked" else 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(f"source preparation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
