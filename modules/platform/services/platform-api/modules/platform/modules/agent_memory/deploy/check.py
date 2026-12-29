"""Inspect the memory module; tests use only an explicitly selected test database."""
from __future__ import annotations

import argparse
import ast
import json
import os
from pathlib import Path
import subprocess
import sys


MODULE = Path(__file__).resolve().parents[1]
SERVICE = next(parent for parent in MODULE.parents if (parent / "app/main.py").is_file()
               and (parent / "modules/_shared").is_dir())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--list-tests", action="store_true")
    args = parser.parse_args()
    tests = sorted(".".join(path.relative_to(SERVICE).with_suffix("").parts)
                   for path in (MODULE / "tests").glob("test_*.py"))
    if args.list_tests:
        print("\n".join(tests))
        return 0
    sources = list(MODULE.rglob("*.py"))
    for source in sources:
        ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
    if args.test:
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("AW_HIL_", "AISTAR_", "AW_CLOUD_"))
               or key.startswith("AW_HIL_MEMORY_TEST_")}
        env["PYTHONPATH"] = str(SERVICE)
        command = [sys.executable, "-B", "-m", "unittest", "-v", *tests]
        return subprocess.run(command, cwd=SERVICE, env=env, check=False).returncode
    print(json.dumps({"module": "agent_memory", "syntax": "passed",
                      "sources": len(sources), "testModules": len(tests),
                      "serviceStarted": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
