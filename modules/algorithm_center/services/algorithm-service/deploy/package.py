"""Build only this service's existing relocatable release; never start a service."""
from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
ROLE = 'algorithm-runtime'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    location = importlib.util.spec_from_file_location("_aw_deploy_layout", PROJECT / "source_layout.py")
    layout = importlib.util.module_from_spec(location)
    location.loader.exec_module(layout)
    root = layout.checkout_root()
    source = root / "deploy/cluster/package_service.py" if root is not None else None
    if source is None or not source.is_file():
        parser.error("Packaging requires this service's source checkout; run the extracted main.py to deploy")
    spec = importlib.util.spec_from_file_location("aw_hil_service_packager", source)
    packager = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(packager)
    try:
        print(packager.build_package(ROLE, args.output, root=root))
    except (OSError, ValueError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
