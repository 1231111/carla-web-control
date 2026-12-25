"""Check or package only the independently deployable services owned by a feature."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def run(feature: str, operation: str, argv=None) -> int:
    registry = json.loads((ROOT / "modules/processes.json").read_text(encoding="utf8"))
    owned = {row["id"]: row for row in registry["processes"] if row.get("feature") == feature}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", choices=sorted(owned))
    if operation == "package":
        parser.add_argument("--output", required=True, type=Path)
        if feature == "scene-editor":
            parser.add_argument("--kind", choices=("source", "runtime"), default="runtime")
    args = parser.parse_args(argv)
    if not owned:
        parser.error("No deployment services are owned by this feature")
    if operation == "package" and args.service is None and len(owned) != 1:
        parser.error("Select one owned service with --service")
    rows = [owned[args.service]] if args.service else list(owned.values())
    for row in rows:
        project = (ROOT / row["project"]).resolve()
        expected = (ROOT / "modules" / feature / "services").resolve()
        if project.parent != expected:
            parser.error("Service project escapes its feature module")
        command = [sys.executable, "-B", str(project / "deploy" / (operation + ".py"))]
        if operation == "package":
            if feature == "scene-editor":
                command.append(args.kind)
            command += ["--output", str(args.output.absolute())]
        result = subprocess.run(command, cwd=project, check=False)
        if result.returncode:
            return result.returncode
    return 0
