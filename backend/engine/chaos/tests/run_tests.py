"""Compile portable C++17 tests and verify their synthetic exports with the production CLI."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
VERIFY = HERE.parents[2] / "scripts" / "verify_wheel_substeps.py"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def verify(path, steps, code, actor=2**32 - 1):
    result = subprocess.run([
        sys.executable, str(VERIFY), str(path), "--steps", str(steps),
        "--capture-id", "0123456789abcdef" * 2, "--world-id", str(2**64 - 1),
        "--actor-id", str(actor),
    ], capture_output=True, text=True, timeout=30)
    require(result.returncode == code, f"{path.name}: {result.stdout} {result.stderr}")
    if code == 1:
        require("identity mismatch" in result.stderr, result.stderr)
        return
    report = json.loads(result.stdout)
    require(report["physicsVerified"] is False and report["forceUnitsVerified"] is False, report)
    return report["wheelSamples"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default=os.environ.get("CXX") or
                        (r"C:\Tools\llvm-mingw\bin\clang++.exe" if os.name == "nt" else "c++"))
    compiler = shutil.which(parser.parse_args().cxx)
    require(compiler, "Specify a C++17 compiler with --cxx or CXX")
    env = dict(os.environ)
    env["PATH"] = str(Path(compiler).parent) + os.pathsep + env.get("PATH", "")
    with tempfile.TemporaryDirectory(prefix="awhil-wheel-tests-") as temp:
        work = Path(temp)
        exe = work / ("test.exe" if os.name == "nt" else "test")
        subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        str(HERE / "WheelRecorderTest.cpp"), "-o", str(exe)],
                       cwd=work, env=env, check=True, timeout=90)
        subprocess.run([str(exe)], cwd=work, env=env, check=True, timeout=30)
        full, missing = work / "full.json", work / "missing.json"
        counts = verify(full, 4096, 0)
        require(counts["complete"] == 16384, counts)
        wheels = json.loads(full.read_bytes())["steps"][-1]["wheels"]
        require([w["slipRatio"] for w in wheels] == [-.1, .2, .1, -1.], "signed slip")
        require(wheels[0]["materialPath"] == r'/Game/Test/"Road"\Surface', "JSON escaping")
        require(wheels[3]["pointCm"] == [4095, 3, 0], "last point")
        counts = verify(missing, 2, 2)
        for name in ("airborne", "missingMaterial", "missingPoint", "lowSpeed", "nonpositiveLoad"):
            require(counts[name] == 2, counts)
        require(counts["complete"] == 0, counts)
        verify(missing, 2, 1, actor=7)
        # Minimal type aliases for a worker-scope unit test only. They do not
        # emulate a solver, physical materials or the Unreal object system.
        (work / "CoreMinimal.h").write_text(
            "#pragma once\n#define CHAOSVEHICLES_API\nusing int32 = int;\n"
            "template<typename T> using TWeakObjectPtr = unsigned;\n", encoding="ascii")
        (work / "PhysicalMaterials").mkdir()
        (work / "PhysicalMaterials/PhysicalMaterial.h").write_text(
            "#pragma once\nclass UPhysicalMaterial;\n", encoding="ascii")
        probe = work / ("scope.exe" if os.name == "nt" else "scope")
        subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-pthread",
                        "-I", str(work), str(HERE / "BridgeProbe.cpp"), str(HERE.parent / "AwHilWheelBridge.cpp"),
                        "-o", str(probe)], cwd=work, env=env, check=True, timeout=90)
        subprocess.run([str(probe)], cwd=work, env=env, check=True, timeout=30)
    print("PASS: worker scope and collector with synthetic inputs (not Unreal)")
    print("PASS: C++17 synthetic recorder and Python CLI (4096 steps, 2 incomplete, wrong actor)")


if __name__ == "__main__":
    main()
