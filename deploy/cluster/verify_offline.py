"""Stage-8 offline pre-flight for the four-host deployment.

Verifies everything that can be verified without the S1/I1/C1/L1 hardware:
release manifests and contract stamps, package inputs, port uniqueness in
the env examples, and the stage-5 single-writer guard. It does NOT prove
four-host latency, throughput, power-loss recovery, engine or HIL behaviour;
those stay unverified until run on the real machines (see
docs/verification/cluster-four-hosts/stage8-checklist.md).

Exit code 0 = all offline checks passed. productionAccepted stays false.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_service import PROJECTS, cluster_runtime_stamp, release_inputs  # noqa: E402


def check_release_manifests():
    problems = []
    for service, (host, directory) in PROJECTS.items():
        spec = json.loads((ROOT / directory / "release.json").read_text())
        if spec.get("clusterRuntime") != cluster_runtime_stamp(spec["shared"]):
            problems.append(f"{service}: stale clusterRuntime stamp")
        try:
            release_inputs(service)
        except Exception as exc:
            problems.append(f"{service}: package inputs invalid: {exc}")
    return problems


def check_ports_unique():
    ports = {}
    problems = []
    for env in sorted(ROOT.glob("modules/*/services/*/config/service.env.example")):
        for line in env.read_text().splitlines():
            if line.startswith("AW_HIL_BIND_PORT="):
                port = line.split("=", 1)[1].strip()
                if port in ports:
                    problems.append(f"port {port} claimed by {ports[port]} and {env.parent.parent.name}")
                ports[port] = env.parent.parent.name
    return problems


def check_writer_guard():
    sys.path.insert(0, str(ROOT / "modules/platform/services/platform-api"))
    from app.data_plane import DataPlane

    problems = []
    try:
        DataPlane(environ={}).require_local_writer("probe")
    except Exception as exc:
        problems.append(f"default local writer refused: {exc}")
    try:
        DataPlane(environ={"AW_HIL_DATA_WRITER": "data-plane"}).require_local_writer("probe")
        problems.append("data-plane mode allowed a local write")
    except PermissionError:
        pass
    return problems


def main():
    checks = {
        "release manifests + contract stamps": check_release_manifests(),
        "bind ports unique": check_ports_unique(),
        "single-writer guard": check_writer_guard(),
    }
    failed = False
    for name, problems in checks.items():
        print(f"{'FAIL' if problems else 'ok  '} {name}")
        for problem in problems:
            print(f"     - {problem}")
            failed = True
    print("offline pre-flight only; four-host latency/throughput/power-loss/"
          "engine/HIL remain UNVERIFIED; productionAccepted=false")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
