"""Build a deterministic self-contained cloud zipapp for existing process transport.

All project imports are frozen in one argv artifact. Run with Python -I -S to
exclude user/site packages and environment import paths; only stdlib is used.
No registry state, credential, CARLA connection or Run is created by this tool.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile


SERVICE = Path(__file__).resolve().parents[1]
ROOT = next((path for path in (SERVICE, *SERVICE.parents) if (path / "cluster_runtime").is_dir()), None)
if ROOT is None: raise ValueError("candidate builder requires its released cluster_runtime package")


def client_import_nodes(name, raw):
    """The bundled Endpoint client cannot reach transport HTTP-server factories.

    Keep the complete unchanged module bytes in the bundle. Only imports under
    these two explicit unused exports are optional; any reference from the
    audited module body/client to those exports requires a fresh review.
    """
    tree = ast.parse(raw, filename=name)
    if name != "cluster_runtime/transport.py": return ast.walk(tree)
    optional = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name in {"service_app", "serve"}]
    if len(optional) != 2: raise ValueError("transport server exports changed; review client closure")
    roots = [node for node in tree.body if node not in optional]
    nodes = [node for top in roots for node in ast.walk(top)]
    if any(isinstance(node, ast.Name) and node.id in {"service_app", "serve"} for node in nodes):
        raise ValueError("client now references optional server factory")
    return nodes


def candidate_bytes(kind="cloud"):
    files = {
        "__main__.py": b"from aw_cloud_control.fault_candidate import main\nraise SystemExit(main())\n",
        "aw_cloud_control/__init__.py": b"",
        "cluster_runtime/__init__.py": b"",
        "aw_cloud_control/reference_candidate.py": (SERVICE / "tools/reference_exam_cloud.py").read_bytes(),
        "aw_cloud_control/fault_candidate.py": (SERVICE / "tools/fault_exam_cloud.py").read_bytes(),
        "aw_cloud_control/reservation.py": (SERVICE / "aw_cloud_control/reservation.py").read_bytes(),
        "cluster_runtime/exam_contracts.py": (ROOT / "cluster_runtime/exam_contracts.py").read_bytes(),
        "cluster_runtime/input_catalog.py": (ROOT / "cluster_runtime/input_catalog.py").read_bytes(),
    }
    if kind == "control":
        control_source = ROOT / "modules/algorithm_center/services/algorithm-service/tools/reference_exam.py"
        if not control_source.is_file():
            raise ValueError("control bundling requires the original algorithm-service reference source in its repository; independent cloud releases support --kind cloud only")
        # Preload the complete project import closure before loading the exact
        # unchanged reference source. Restore isolated import paths after its
        # standalone-script bootstrap and before invoking its NDJSON loop.
        files.pop("aw_cloud_control/reference_candidate.py")
        files.pop("aw_cloud_control/fault_candidate.py")
        files.pop("aw_cloud_control/reservation.py")
        files.pop("aw_cloud_control/__init__.py")
        files.update({
            "__main__.py": b"import sys\nfrom cluster_runtime import exam_contracts, transport\npaths = list(sys.path)\nfrom aw_hil_candidate import reference\nsys.path[:] = paths\nreference.main()\n",
            "aw_hil_candidate/__init__.py": b"",
            "aw_hil_candidate/reference.py": control_source.read_bytes(),
            "cluster_runtime/transport.py": (ROOT / "cluster_runtime/transport.py").read_bytes(),
        })
    elif kind != "cloud": raise ValueError("cloud/control candidate bundle required")
    modules = {name[:-3].replace("/", ".") for name in files if name.endswith(".py")}
    modules |= {name.removesuffix(".__init__") for name in modules if name.endswith(".__init__")}
    for name, raw in files.items():
        if not name.endswith(".py"): continue
        package = name.rsplit("/", 1)[0].replace("/", ".") if "/" in name else ""
        for node in client_import_nodes(name, raw):
            if isinstance(node, ast.Import): imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = package.rsplit(".", node.level-1)[0] if node.level else ""
                imports = [".".join(part for part in (base, node.module) if part)]
            else: continue
            for target in imports:
                if target.split(".")[0] in sys.stdlib_module_names: continue
                if target not in modules:
                    raise ValueError("unfrozen project import: " + name + " -> " + target)
    manifest = {"contractVersion": "aw-hil.exam-candidate-bundle/1", "objectType": "cloud_control" if kind == "cloud" else "control",
        **({"policyVersion": "aw-hil.shared-conflict-reservation/1"} if kind == "cloud" else {}),
        **({"optionalUnreachableServerDependencies": {"module": "cluster_runtime/transport.py",
            "exports": ["service_app", "serve"], "dependencies": ["fastapi", "starlette", "uvicorn"],
            "scope": "control candidate uses Endpoint only; full transport source preserved"}} if kind == "control" else {}),
        "files": [{"path": name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
                  for name, raw in sorted(files.items())]}
    files["bundle-manifest.json"] = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_STORED) as archive:
        for name, raw in sorted(files.items()):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o444 << 16
            archive.writestr(info, raw)
    return output.getvalue(), manifest


def build(output, kind="cloud"):
    raw, manifest = candidate_bytes(kind)
    output = Path(output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as stream: stream.write(raw)
    return {"path": str(output), "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "manifest": manifest}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--kind", choices=("cloud", "control"), default="cloud")
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.kind), ensure_ascii=False, sort_keys=True, indent=2))


if __name__ == "__main__": main()
