"""Build the independent scene-editor source or runtime package."""
import argparse
import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("source", "runtime"))
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("editor_delivery", ROOT / "tools/editor.py")
    editor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(editor)
    editor.package(args)


if __name__ == "__main__":
    main()
