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
    try:
        result=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=340,check=False)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError('Blender流水线超时，未确认导出') from exc
    if result.returncode in (3,501): raise BlenderUnavailable(result.stderr.strip())
    if result.returncode in (4,504): raise TimeoutError(result.stderr.strip())
    if result.returncode in (2,422): raise ValueError(result.stderr.strip())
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
    def data(response, label):
        if response.status_code != 200:
            raise RuntimeError(f'{label}失败（{response.status_code}）')
        try:
            envelope = response.json()
        except ValueError as exc:
            raise RuntimeError(f'{label}回执不是有效 JSON') from exc
        if (not isinstance(envelope, dict) or type(envelope.get('code')) is not int
                or envelope['code'] != 0 or not isinstance(envelope.get('data'), dict)):
            raise RuntimeError(f'{label}回执未确认')
        return envelope['data']
    with httpx.Client(timeout=timeout, transport=transport, follow_redirects=False, headers={'X-AW-User': user}) as client:
        upload = client.post(f"{base}/files", content=raw,
                             headers={'Content-Type': 'model/gltf-binary', 'X-Asset-Sha256': digest})
        body = data(upload, '资产原件上传')
        if body.get('sha256') != digest or body.get('storageVerified') is not True:
            raise RuntimeError('资产原件上传回执与摘要不一致')
        created = client.post(base, json={'asset': asset})
        row = data(created, 'ActorAsset登记')
        if ((row.get('config') or {}).get('source') or {}).get('sha256') != digest:
            raise RuntimeError('ActorAsset登记读回摘要不一致')
        readback = client.get(f"{base}/{asset['assetId']}")
        back = data(readback, 'ActorAsset独立读回')
        expected = row.get('config') or row
        actual = back.get('config') or back
        if (actual.get('assetId') != asset['assetId'] or actual.get('version') != asset.get('version')
                or (actual.get('source') or {}).get('sha256') != digest
                or any(actual.get(key) != value for key, value in expected.items())):
            raise RuntimeError('ActorAsset独立读回与登记内容不一致')
        return row
