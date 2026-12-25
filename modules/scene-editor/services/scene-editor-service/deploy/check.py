"""Check scene-editor source and its fixed package boundary without serving it."""
import argparse
import compileall
import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list-tests", action="store_true")
    args = parser.parse_args()
    if args.list_tests:
        for tree in (ROOT / "api", ROOT / "tests"):
            for path in sorted(tree.rglob("test_*.py")):
                print(path.relative_to(ROOT).as_posix())
        return 0
    for tree in ("api/app", "tools", "deploy"):
        if not compileall.compile_dir(str(ROOT / tree), quiet=1):
            return 1
    spec = importlib.util.spec_from_file_location("editor_delivery", ROOT / "tools/editor.py")
    editor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(editor)
    editor.check_foundation()
    print("scene-editor source and foundation: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
