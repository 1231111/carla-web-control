"""Blender headless pipeline boundary; no fake success when Blender is absent."""
from __future__ import annotations
import os, subprocess, sys, hashlib
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parents[2]; RUNNER=ROOT/'tools/blender/run.py'
class BlenderUnavailable(RuntimeError): pass

def export(kind: str, source: str, output: str, report: str):
    blender=Path(os.environ.get('SCENE_EDITOR_BLENDER',''))
    if not blender.is_file(): raise BlenderUnavailable('Blender 4.5.18 LTS 未接入，请设置 SCENE_EDITOR_BLENDER')
    cmd=[sys.executable,str(RUNNER),'--blender',str(blender),'--kind',kind,'--source',source,'--output',output,'--report',report]
    result=subprocess.run(cmd,capture_output=True,text=True,timeout=330,check=False)
    if result.returncode==501: raise BlenderUnavailable(result.stderr.strip())
    if result.returncode==504: raise TimeoutError(result.stderr.strip())
    if result.returncode==422: raise ValueError(result.stderr.strip())
    if result.returncode: raise ValueError((result.stderr or result.stdout)[-2000:])
    return {'output': output, 'report': report}


def register_candidate(output: str, asset: dict, *, platform_url: str, user: str,
                       timeout: float = 15, transport=None) -> dict:
    """Upload then register one exported candidate through the sole platform registry.

    The caller supplies an authenticated gateway header. Writes are single-shot;
    an uncertain response is raised and never replayed automatically.
    """
    if not user or not isinstance(user, str): raise ValueError('需要可信用户身份')
    raw = Path(output).read_bytes(); digest = hashlib.sha256(raw).hexdigest()
    source = asset.get('source') or {}
    if source.get('sha256') != digest: raise ValueError('导出资产摘要与登记契约不一致')
    base = platform_url.rstrip('/') + '/api/v1/resources/actor-assets'
    with httpx.Client(timeout=timeout, transport=transport, follow_redirects=False, headers={'X-AW-User': user}) as client:
        upload = client.post(f"{base}/{asset['assetId']}/files", content=raw,
                             headers={'Content-Type': 'model/gltf-binary'})
        if upload.status_code != 200: raise RuntimeError(f'资产原件上传失败（{upload.status_code}）')
        body = upload.json().get('data') or {}
        if body.get('sha256') != digest or body.get('storageVerified') is not True:
            raise RuntimeError('资产原件上传回执与摘要不一致')
        created = client.post(base, json={'asset': asset})
        if created.status_code != 200: raise RuntimeError(f'ActorAsset登记失败（{created.status_code}）')
        row = created.json().get('data') or {}
        if ((row.get('config') or {}).get('source') or {}).get('sha256') != digest:
            raise RuntimeError('ActorAsset登记读回摘要不一致')
        return row
