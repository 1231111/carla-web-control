"""Install-independent launcher for the verified external Blender binary."""
from __future__ import annotations
import argparse, json, os, subprocess, sys
from pathlib import Path

def main():
    p=argparse.ArgumentParser(); p.add_argument('--blender', type=Path); p.add_argument('--kind', required=True); p.add_argument('--source', type=Path, required=True); p.add_argument('--output', type=Path, required=True); p.add_argument('--report', type=Path, required=True); a=p.parse_args()
    blender=a.blender or Path(os.environ.get('SCENE_EDITOR_BLENDER',''))
    if not blender.is_file(): print('Blender 4.5.18 LTS 未接入，请设置 SCENE_EDITOR_BLENDER', file=sys.stderr); return 3
    try:
        version = subprocess.run([str(blender), '--version'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        print('Blender版本读取失败', file=sys.stderr); return 3
    if version.returncode or not version.stdout.splitlines() or version.stdout.splitlines()[0].split()[:2] != ['Blender','4.5.18']:
        print('Blender版本不符，需要官方4.5.18 LTS', file=sys.stderr); return 2
    if a.kind not in ('vehicle','pedestrian','traffic-light','obstacle') or not a.source.is_file():
        print('资产分类或源文件无效', file=sys.stderr); return 2
    script=Path(__file__).with_name('export_pipeline.py')
    cmd=[str(blender),'--background','--factory-startup','--disable-autoexec','--python-exit-code','1','--python',str(script),'--','--kind',a.kind,'--source',str(a.source),'--output',str(a.output),'--report',str(a.report)]
    try: return subprocess.run(cmd, check=False, timeout=300).returncode
    except subprocess.TimeoutExpired: print('Blender流水线超时，未确认导出',file=sys.stderr); return 4
if __name__=='__main__': sys.exit(main())
