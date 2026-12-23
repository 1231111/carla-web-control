"""One isolated real-Blender round trip; explicitly skipped without Blender."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


BLENDER = os.environ.get('SCENE_EDITOR_MODELING_BLENDER') or os.environ.get('SCENE_EDITOR_BLENDER')
SCRIPT = Path(__file__).with_name('modeling.py').resolve()


@unittest.skipUnless(BLENDER and Path(BLENDER).is_file(), '真实 Blender 未配置')
class ModelingReadbackTests(unittest.TestCase):
    def test_chinese_node_names_generate_a_real_vehicle(self):
        with tempfile.TemporaryDirectory(prefix='awhil-localized-nodes-') as folder:
            work = Path(folder)
            probe = work / 'probe.py'
            probe.write_text('''
import json,runpy,bpy
from pathlib import Path
work=Path(WORK)
bpy.context.preferences.view.language='zh_HANS'
bpy.context.preferences.view.use_translate_new_dataname=True
probe=bpy.data.materials.new('中文节点探针');probe.use_nodes=True
names=[node.name for node in probe.node_tree.nodes]
assert any(node.type=='BSDF_PRINCIPLED' and node.name!='Principled BSDF' for node in probe.node_tree.nodes),names
m=runpy.run_path(SCRIPT)
m['clean']()
params={'length':4.7,'width':1.86,'height':1.48,'wheelbase':2.8,'track':1.6,'wheelRadius':0.33,'wheelWidth':0.23}
m['build_vehicle'](params)
report=m['report']('vehicle',params)
glb,fbx=m['export_all'](str(work/'build'))
result=m['readback_exports'](glb,fbx,'vehicle',params,report)
assert result['passed'],json.dumps(result,ensure_ascii=False)
(work/'result.json').write_text(json.dumps({'localizedNodeNames':names,'passed':True}),encoding='utf-8')
'''.replace('SCRIPT', repr(str(SCRIPT))).replace('WORK', repr(str(work))), encoding='utf-8')
            done = subprocess.run([BLENDER, '--background', '--factory-startup', '--disable-autoexec',
                                   '--python-exit-code', '1', '--python', str(probe)],
                                  cwd=work, capture_output=True, text=True,
                                  encoding='utf-8', errors='replace', timeout=90)
            self.assertEqual(done.returncode, 0, (done.stdout + done.stderr)[-8000:])
            self.assertTrue(json.loads((work/'result.json').read_text(encoding='utf-8'))['passed'])

    def test_real_exports_and_corrupt_file_rejection(self):
        # All files, including .blend and embedded FBX textures, stay outside the release.
        with tempfile.TemporaryDirectory(prefix='awhil-readback-') as folder:
            work = Path(folder)
            probe = work / 'probe.py'
            probe.write_text('''
import json, os, runpy
from pathlib import Path
m = runpy.run_path(SCRIPT)
work = Path(WORK)
fixtures = {
    'vehicle': {'length':4.7,'width':1.86,'height':1.48,'wheelbase':2.8,'track':1.6,'wheelRadius':0.33,'wheelWidth':0.23},
    'person': {'height':1.75,'build':1.0,'animation':'walk'},
    'traffic-light': {'poleHeight':4.2,'armLength':2.5,'headCount':1,'lampRadius':0.14},
}
results = {}
for kind, params in fixtures.items():
    m['clean']()
    m['BUILDERS'][kind](params)
    expected = m['report'](kind, params)
    glb, fbx = m['export_all'](str(work / kind))
    result = m['readback_exports'](glb, fbx, kind, params, expected)
    results[kind] = result
    assert result['passed'], json.dumps({kind:result},ensure_ascii=False)
    for artifact in result['formats'].values():
        bounds = artifact['report']['collisionBounds']
        assert bounds and all(a < b for a,b in zip(bounds['min'], bounds['max']))
        assert artifact['report']['coordinateFrame']['space'] == 'model-world'
bad = work / 'broken.glb'
bad.write_bytes(b'glTF' + bytes(60))
result = m['readback_export'](str(bad),'glb','vehicle',fixtures['vehicle'],{})
assert not result['passed'], result
(work / 'result.json').write_text(json.dumps({'models':results,'corruptRejected':True}),encoding='utf-8')
'''.replace('SCRIPT', repr(str(SCRIPT))).replace('WORK', repr(str(work))), encoding='utf-8')
            done = subprocess.run([BLENDER, '--background', '--factory-startup', '--disable-autoexec',
                                   '--python-exit-code', '1', '--python', str(probe)],
                                  cwd=work, capture_output=True, text=True,
                                  encoding='utf-8', errors='replace', timeout=180)
            self.assertEqual(done.returncode, 0, (done.stdout + done.stderr)[-16000:])
            result = json.loads((work / 'result.json').read_text(encoding='utf-8'))
            self.assertTrue(result['corruptRejected'])
            self.assertEqual(set(result['models']), {'vehicle', 'person', 'traffic-light'})
            self.assertTrue(all(row['passed'] for row in result['models'].values()))


if __name__ == '__main__':
    unittest.main()
