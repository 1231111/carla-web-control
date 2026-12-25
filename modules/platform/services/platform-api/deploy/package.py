"""Build only the platform process release; do not start or switch services."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys


PROJECT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    root = next((parent for parent in PROJECT.parents
                 if PROJECT == parent / "modules/platform/services/platform-api"
                 and (parent / "PRODUCT_SPEC.md").is_file()
                 and (PROJECT / "run.sh").is_file()), None)
    if root is None:
        parser.error("Packaging requires the source checkout")
    sys.path.insert(0, str(root))
    from deploy.cluster.package_service import build_package
    print(build_package("platform-api", args.output, root=root))


if __name__ == "__main__":
    main()
