"""Explicitly publish the small shared UI input. Normal editor builds never run this."""
from pathlib import Path
import argparse
import gzip
import hashlib
import io
import json
import subprocess
import tarfile


def publish(source_root: Path, output: Path):
    source_root = source_root.resolve(strict=True)
    specs = {
        "glbLoader.ts": "apps/sim-workstation/src/shared/glbLoader.ts",
        "theme/theme.ts": "apps/sim-workstation/src/shared/theme/theme.ts",
        "theme/tokens.css": "apps/sim-workstation/src/shared/theme/tokens.css",
    }
    files = {}
    sources = {}
    for name, relative in specs.items():
        path = source_root / relative
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("Missing or redirected shared tool " + relative)
        data = path.read_bytes().replace(b"\r\n", b"\n")
        files[name] = data
        sources[name] = {"path": relative, "sha256": hashlib.sha256(data).hexdigest()}
    package = {
        "name": "@aw-hil/editor-foundation", "version": "1.0.0", "private": True,
        "license": "UNLICENSED", "type": "module", "sideEffects": ["**/*.css"],
        "exports": {"./glbLoader": "./glbLoader.ts", "./theme/theme": "./theme/theme.ts",
                    "./theme/tokens.css": "./theme/tokens.css"},
        "peerDependencies": {"vue": "3.4.31", "three": "0.167.1"},
    }
    files["package.json"] = (json.dumps(package, indent=2) + "\n").encode()
    origin = subprocess.check_output(["git", "-C", str(source_root), "rev-parse", "HEAD"]).decode().strip()
    provenance = {"sourceCommit": origin, "package": package["name"], "version": "1.0.0", "sources": sources}
    files["PROVENANCE.json"] = (json.dumps(provenance, indent=2) + "\n").encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo("package/" + name)
            info.size = len(data)
            info.mode = 0o644
            info.mtime = 0
            tar.addfile(info, io.BytesIO(data))
    with output.open("wb") as stream, gzip.GzipFile(fileobj=stream, mode="wb", mtime=0, filename="") as packed:
        packed.write(archive.getvalue())
    stamp = {"file": output.name, "sha256": hashlib.sha256(output.read_bytes()).hexdigest(), **provenance}
    output.with_suffix(output.suffix + ".json").write_text(json.dumps(stamp, indent=2) + "\n", encoding="utf8")
    print(output.name, stamp["sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    publish(args.source_root, args.output)
