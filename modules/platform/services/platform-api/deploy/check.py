"""Validate this process's declared runtime files without loading live repositories."""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]


def local_file(relative):
    path = PROJECT / relative
    if (not path.is_file() or path.resolve() != path
            or not path.resolve().is_relative_to(PROJECT)):
        raise ValueError("Missing or redirected process source: " + relative)
    return path


def main():
    release = json.loads(local_file("release.json").read_text(encoding="utf8"))
    paths = list(release["files"])
    paths.append(release["modulePackage"])
    for owner, files in release["moduleBundles"].items():
        paths.extend("modules/" + owner + "/" + relative for relative in files)
    for relative in paths:
        source = local_file(relative)
        if source.suffix == ".py":
            ast.parse(source.read_text(encoding="utf-8-sig"), filename=str(source))
    shared = PROJECT / "cluster_runtime"
    if not shared.is_dir():
        source = next((parent for parent in PROJECT.parents
                       if PROJECT == parent / "modules/platform/services/platform-api"
                       and (parent / "PRODUCT_SPEC.md").is_file()
                       and (PROJECT / "run.sh").is_file()), None)
        if source is None:
            raise ValueError("Missing packaged shared contracts")
        shared = source / "cluster_runtime"
    for name, digest in release["clusterRuntime"]["sha256"].items():
        source = shared / (name + ".py")
        if source.is_symlink() or hashlib.sha256(source.read_bytes()).hexdigest() != digest:
            raise ValueError("Shared contract stamp mismatch: " + name)
    print(json.dumps({"service": "platform-api", "ownedRuntimeFiles": len(paths),
                      "source": "service-local", "serviceStarted": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
