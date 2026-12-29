"""Check/import the facade without bytecode writes or a running host."""
import argparse
import ast
import importlib
import json
from pathlib import Path
import sys

SERVICE = next(parent for parent in Path(__file__).resolve().parents
               if (parent / "app/main.py").is_file() and (parent / "modules/_shared").is_dir())

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import", dest="import_sources", action="store_true")
    parser.add_argument("--list-tests", action="store_true")
    args = parser.parse_args()
    module = Path(__file__).resolve().parents[1]
    tests = sorted(str(path.relative_to(SERVICE)) for path in (module / "tests").glob("test_*.py"))
    if args.list_tests:
        print("\n".join(tests))
        return 0
    sources = list(module.rglob("*.py"))
    for source in sources:
        ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
    if args.import_sources:
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(SERVICE))
        manifest = json.loads((module / "module.json").read_bytes())
        for name in manifest["importModules"]:
            importlib.import_module(name)
    print(json.dumps({"module": "scene_assets", "pythonSources": len(sources),
                      "testModules": len(tests), "serviceStarted": False}))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
