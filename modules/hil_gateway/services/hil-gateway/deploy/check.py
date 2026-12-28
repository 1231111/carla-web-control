"""Parse owned source and validate deployment without a listener/device."""
from pathlib import Path
import ast
import json
import hashlib
ROOT=Path(__file__).resolve().parents[1]
if __name__=='__main__':
    for p in ROOT.rglob('*.py'):
        if '__pycache__'not in p.parts:ast.parse(p.read_text(encoding='utf8'),filename=str(p))
    info=json.loads((ROOT/'module.json').read_bytes())
    release=json.loads((ROOT/'release.json').read_bytes())
    runtime_release=(ROOT/'cluster_runtime').is_dir()
    for field in ('api','business','contracts','tests','deploy'):
        if field!='tests' or not runtime_release:assert(ROOT/info[field]).is_dir()
    for relative in release['files']:
        path=ROOT/relative
        assert path.is_file() and path.resolve()==path and path.resolve().is_relative_to(ROOT)
    shared=ROOT/'cluster_runtime'
    if not runtime_release:shared=ROOT.parents[3]/'cluster_runtime'
    for name,digest in release['clusterRuntime']['sha256'].items():
        path=shared/(name+'.py')
        assert path.is_file() and not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest()==digest
    print('HIL source/deployment boundary: ok; real hardware acceptance blocked')
