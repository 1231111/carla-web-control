"""Content-build gates. Structural fixtures never count as UE/Blender assets."""
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
import threading
import tarfile

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('content_pipeline', HERE/'pipeline.py')
P = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(P)
CARLA = Path(os.environ.get('AWHIL_TEST_CARLA_ROOT', 'U:/tool/Carla-1.0-Win64-Shipping'))


def glb_fixture():
    binary=struct.pack('<9f',0,0,0,1,0,0,0,1,0)
    doc={'asset':{'version':'2.0'},'buffers':[{'byteLength':len(binary)}],
         'bufferViews':[{'buffer':0,'byteLength':len(binary)}],
         'accessors':[{'bufferView':0,'componentType':5126,'type':'VEC3','count':3}],
         'meshes':[{'primitives':[{'attributes':{'POSITION':0}}]}],'nodes':[{'name':'obstacle','mesh':0}]}
    raw=json.dumps(doc).encode();raw+=b' '*(-len(raw)%4)
    body=struct.pack('<II',len(raw),0x4E4F534A)+raw+struct.pack('<II',len(binary),0x004E4942)+binary
    return struct.pack('<4sII',b'glTF',2,len(body)+12)+body


def package_fixture(folder):
    data={'source.blend':b'BLENDER'+bytes(20),'model.fbx':b'Kaydara FBX Binary  \x00'+bytes(20),
          'model.glb':glb_fixture(),'parametric.json':b'{}','validation.json':b'{"passed":true}'}
    readback={'passed':True,'formats':{name:{'passed':True,'bytes':len(data['model.'+name])} for name in ('glb','fbx')}}
    report={'dimensions':[2,.5,.8],'parts':['body','collision_body'],'bones':[],'exportReadback':readback}
    data['report.json']=json.dumps(report).encode()
    manifest={'contract':'aw-hil.modeling/1','modelId':'mdl-fixture','version':1,'type':'obstacle',
        'units':'meter','forwardAxis':'+X','upAxis':'+Z','license':{'id':'test-fixture','verified':True},
        'hashes':{name:hashlib.sha256(raw).hexdigest() for name,raw in data.items()}}
    data['manifest.json']=json.dumps(manifest).encode()
    package=folder/'fixture.zip'
    with zipfile.ZipFile(package,'w') as archive:
        for name,raw in data.items():archive.writestr(name,raw)
    receipt={'files':{name:hashlib.sha256(raw).hexdigest() for name,raw in data.items()},
             'packageSha256':P.digest(package),'inputIdentity':None}
    receipt['deliverySha256']=P.canonical(receipt)
    delivery=folder/'delivery.json';delivery.write_text(json.dumps(receipt),encoding='utf-8')
    return package,delivery


class ContentBuildTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='awhil-content-contract-')
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()

    def test_plan_is_idempotent_and_blocked_without_native_tools(self):
        package,delivery=package_fixture(self.root)
        config={'carlaRoot':str(CARLA),'targetPlatform':'Win64','workRoot':str(self.root/'jobs')}
        profile={'schemaVersion':'aw-hil.ue-asset-profile/1','kind':'obstacle','importScale':1.0,
                 'blueprintId':'static.prop.fixture','catalog':{'Props':[{'Name':'Fixture','Size':'Medium'}]},'collisionAnchor':'Visual'}
        first=P.plan_build(package,delivery,profile,config,self.root/'jobs')
        again=P.plan_build(package,delivery,profile,config,self.root/'jobs')
        self.assertEqual(first,again)
        self.assertEqual(first['status'],'BLOCKED')
        self.assertIn('missing:ue-commandlet',first['blockedReasons'])
        self.assertIn('missing:matching-base-release-metadata-Windows-AssetRegistry',first['blockedReasons'])
        # Blocked execute never launches a worker/editor/cooker.
        with mock.patch('subprocess.Popen',side_effect=AssertionError('must not execute')):
            self.assertEqual(P.execute_build(Path(first['planPath']))['status'],'BLOCKED')
        self.assertFalse((Path(first['planPath']).parent/'build-receipt.json').exists())

    def test_modified_plan_envelope_is_rejected_before_tool_execution(self):
        package,delivery=package_fixture(self.root)
        plan=P.plan_build(package,delivery,{'schemaVersion':'aw-hil.ue-asset-profile/1','kind':'obstacle'},
                          {'carlaRoot':str(CARLA)},self.root/'jobs')
        path=Path(plan['planPath']);plan['status']='PLANNED';plan['blockedReasons']=[]
        path.write_text(json.dumps(plan),encoding='utf-8')
        with mock.patch('subprocess.Popen',side_effect=AssertionError('must not execute')):
            result=P.execute_build(path)
        self.assertEqual(result['status'],'FAILED')
        self.assertIn('plan-envelope-was-modified',result['error'])

    def test_vehicle_and_walker_semantic_gates_never_invent_rigs(self):
        base={'schemaVersion':'aw-hil.ue-asset-profile/1','importScale':1.0,'blueprintId':'vehicle.fixture.test',
              'catalog':{},'collisionAnchor':'body'}
        vehicle=P.profile_blockers({**base,'kind':'vehicle'},{'type':'vehicle'}, {'parts':['body'],'bones':[]}, 'a'*64)
        self.assertIn('source-has-no-skeletal-rig',vehicle)
        self.assertIn('four-skin-bound-wheel-bones-required',vehicle)
        walker=P.profile_blockers({**base,'kind':'person'},{'type':'person'}, {'parts':['body'],'bones':['spine']}, 'a'*64)
        self.assertIn('CARLA-shared-pedestrian-skeleton-required',walker)
        self.assertIn('source-specific-rig-review-evidence-required',walker)

    def test_cancel_and_interrupted_execution_never_relaunch_tools(self):
        package,delivery=package_fixture(self.root)
        result=P.plan_build(package,delivery,{}, {},self.root/'jobs')
        path=Path(result['planPath'])
        plan=P.load_json(path)
        # A READY admission fixture lets us exercise cancellation/recovery
        # before the executor probes tools. It is never an asset/UE success.
        plan['status']='READY'
        plan['planSha256']=P.canonical({k:v for k,v in plan.items() if k!='planSha256'})
        path.write_text(json.dumps(plan),encoding='utf-8')
        event=threading.Event();event.set()
        with mock.patch('subprocess.Popen',side_effect=AssertionError('must not execute')):
            cancelled=P.execute_build(path,event)
            self.assertEqual(cancelled['status'],'CANCELLED')
            self.assertEqual(P.execute_build(path),cancelled)
            execution=path.parent/'execution.json'
            execution.write_text(json.dumps({'status':'RUNNING','planSha256':plan['planSha256']}),encoding='utf-8')
            self.assertEqual(P.execute_build(path)['status'],'UNKNOWN')
        self.assertFalse((path.parent/'project').exists())
        self.assertFalse((path.parent/'build-receipt.json').exists())

    def phase_build(self):
        executor = P.module('tested_content_executor',HERE/'executor.py')
        plan = {'planSha256':'a'*64, 'inputs':{'config':{},'profile':{}},
            'implementation':{'executor.py':P.digest(HERE/'executor.py'),
                'log_driver.py':P.digest(HERE/'log_driver.py'),
                'tool_process.py':P.digest(HERE.parents[1]/'api/app/tool_process.py')}}
        return executor, executor.Build(self.root,plan,threading.Event())

    def test_actual_child_phase_keeps_its_name_and_persists_logs_and_cleanup(self):
        _,build = self.phase_build()
        build.phase('01-real-python',[sys.executable,'-c',"print('owned child completed')"],self.root)
        phase = self.root/'phases/01-real-python'
        self.assertEqual((phase/'stdout.log').read_text().strip(),'owned child completed')
        process = P.load_json(phase/'process.json')
        self.assertEqual(process['status'],'ran')
        self.assertEqual(process['exitCode'],0)
        self.assertIs(process['cleanupConfirmed'],True)
        self.assertEqual(P.load_json(self.root/'execution.json')['phases'][0]['name'],'01-real-python')

    def test_actual_failed_child_has_durable_nonzero_evidence(self):
        executor,build = self.phase_build()
        with self.assertRaisesRegex(executor.PhaseError,'tool-phase-failed:02-failure'):
            build.phase('02-failure',[sys.executable,'-c',"import sys; print('actual failure',file=sys.stderr); sys.exit(7)"],self.root)
        phase = self.root/'phases/02-failure'
        self.assertIn('actual failure',(phase/'stderr.log').read_text())
        self.assertEqual(P.load_json(phase/'process.json')['exitCode'],7)
        self.assertIs(P.load_json(phase/'process.json')['cleanupConfirmed'],True)

    def test_actual_running_child_cancellation_cleans_the_owned_tree(self):
        executor,build = self.phase_build()
        marker = self.root/'child-started'
        finished = threading.Event()
        def cancel_started_child():
            while not finished.wait(.01):
                if marker.exists():
                    build.cancelled.set()
                    return
        watcher = threading.Thread(target=cancel_started_child)
        watcher.start()
        try:
            with self.assertRaises(executor.PhaseError) as caught:
                build.phase('03-cancel',[sys.executable,'-c',
                    "from pathlib import Path; import time; Path('child-started').write_text('started'); time.sleep(30)"],self.root,timeout=10)
            self.assertEqual(caught.exception.status,'CANCELLED')
        finally:
            finished.set(); watcher.join(timeout=2)
        self.assertTrue(marker.exists())
        process = P.load_json(self.root/'phases/03-cancel/process.json')
        self.assertEqual(process['status'],'cancelled')
        self.assertIs(process['cleanupConfirmed'],True)

    def test_implementation_change_cannot_start_the_next_phase(self):
        executor,build = self.phase_build()
        build.plan['implementation']['executor.py']='0'*64
        with self.assertRaisesRegex(executor.PhaseError,'build-implementation-changed:executor.py'):
            build.phase('04-must-not-start',[sys.executable,'-c',"raise SystemExit(0)"],self.root)
        self.assertFalse((self.root/'phases').exists())

    def test_isolated_plugin_descriptor_is_restored_byte_for_byte_on_failure(self):
        executor = P.module('tested_content_descriptor',HERE/'executor.py')
        path = self.root/'Fixture.uplugin'
        original = b'{"ExplicitlyLoaded": true, "EnabledByDefault": true, "FileVersion":3}\n'
        path.write_bytes(original)
        for fail in (False,True):
            try:
                with executor.editor_plugin_descriptor(path):
                    self.assertIs(P.load_json(path)['ExplicitlyLoaded'],False)
                    self.assertIs(P.load_json(path)['EnabledByDefault'],False)
                    if fail: raise RuntimeError('editor process failed')
            except RuntimeError:
                self.assertTrue(fail)
            self.assertEqual(path.read_bytes(),original)

    def metadata(self, members):
        path = self.root/'base-metadata.tar.gz'
        with tarfile.open(path,'w:gz') as archive:
            for name in members:
                entry = tarfile.TarInfo(name); entry.size=64
                archive.addfile(entry,io.BytesIO(b'not-a-native-registry-structural-fixture'.ljust(64,b'!')))
        return path

    def test_base_metadata_requires_both_registries_from_the_same_windows_release(self):
        registry = 'Releases/carla-1.0-Win64/Windows/AssetRegistry.bin'
        development = 'Releases/carla-1.0-Win64/Windows/Metadata/DevelopmentAssetRegistry.bin'
        path = self.metadata([registry,development])
        inspected = P.inspect_base_metadata(path)
        self.assertEqual(inspected['baseRelease'],'carla-1.0-Win64')
        self.assertEqual(len(inspected['registries']),2)
        for members in ([registry],[registry,development.replace('carla-1.0-Win64','other-base')]):
            with self.assertRaisesRegex(ValueError,'matching-Windows-DevelopmentAssetRegistry-required'):
                P.base_metadata(self.metadata(members))
        path = self.metadata([registry,development]);path.write_bytes(path.read_bytes()[:-6])
        with self.assertRaises((EOFError,OSError,tarfile.TarError)):
            P.base_metadata(path)

    def test_source_tool_location_is_explicit_and_independent_of_target_runtime(self):
        config={'carlaRoot':str(self.root/'TargetRuntime'),'carlaSourceRoot':str(self.root/'CarlaSource')}
        self.assertEqual(P.pack_tool(config),self.root/'CarlaSource/Util/ContentPacks/carla_pack.py')
        self.assertEqual(P.source_root(config),self.root/'CarlaSource')
        config.pop('carlaSourceRoot')
        self.assertEqual(P.pack_tool(config),self.root/'TargetRuntime/Tools/carla_pack.py')

    def test_remote_target_observation_is_pinned_without_a_fake_runtime_directory(self):
        runtime = self.root/'Runtime'
        executable = runtime/'CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe'
        executable.parent.mkdir(parents=True);executable.write_bytes(b'target-observation-fixture')
        (runtime/'BaseRelease').write_text('carla-1.0-Win64',encoding='utf8')
        (runtime/'VERSION').write_bytes(b'Carla git hash: code\r\nContent git hash: content\r\nUnrealEngine git hash: engine\r\n')
        observed = P.capture_target_runtime(runtime)
        self.assertEqual(observed['versionSha256'],P.digest(runtime/'VERSION'))
        receipt = self.root/'observed.json';receipt.write_text(json.dumps(observed),encoding='utf8')
        config = {'targetRuntimeReceipt':str(receipt),'targetRuntimeReceiptSha256':P.digest(receipt)}
        self.assertEqual(P.target_runtime(config),observed)
        with self.assertRaisesRegex(ValueError,'exactly-one'):
            P.target_runtime({**config,'carlaRoot':str(runtime)})
        receipt.write_text(json.dumps({**observed,'baseRelease':'other'}),encoding='utf8')
        with self.assertRaisesRegex(ValueError,'receipt-digest-mismatch'):
            P.target_runtime(config)
        receipt.write_text(json.dumps({**observed,'versionText':'modified'}),encoding='utf8')
        with self.assertRaisesRegex(ValueError,'invalid-target-runtime'):
            P.target_runtime({**config,'targetRuntimeReceiptSha256':P.digest(receipt)})

    def test_carla_project_definition_link_is_copied_but_other_links_are_rejected(self):
        project=self.root/'Unreal/CarlaUnreal';project.mkdir(parents=True);(project/'CarlaUnreal.uproject').write_text('{}')
        for name in ('Content/fixture.uasset','Binaries/Win64/fixture.dll','Config/DefaultEngine.ini'):
            path=project/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'structural-path-fixture')
        plugins=project/'Plugins'/'Carla';plugins.mkdir(parents=True)
        for plugin in (plugins,project/'Plugins/CarlaTools'):
            plugin.mkdir(parents=True,exist_ok=True)
            for name in ('Definitions.def','Includes.def','Libraries.def','Options.def'):
                target=self.root/'Build/Unreal'/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text('generated definitions')
                (plugin/name).symlink_to(target)
        listed=P.project_files(project/'CarlaUnreal.uproject')
        self.assertEqual(listed['Plugins/Carla/Definitions.def']['bytes'],len('generated definitions'))
        (plugins/'bad.txt').symlink_to(target)
        with self.assertRaisesRegex(ValueError,'linked-or-invalid-project-file'):
            P.project_files(project/'CarlaUnreal.uproject')
        (plugins/'bad.txt').unlink()
        (plugins/'Definitions.def').unlink()
        unrelated=self.root/'Other.def';unrelated.write_text('unrelated')
        (plugins/'Definitions.def').symlink_to(unrelated)
        with self.assertRaisesRegex(ValueError,'linked-or-invalid-project-file'):
            P.project_files(project/'CarlaUnreal.uproject')

    def test_workspace_must_not_overlap_the_original_project(self):
        package,delivery=package_fixture(self.root)
        for output in (self.root/'Project/Jobs',self.root):
            with self.assertRaisesRegex(ValueError,'disjoint'):
                P.plan_build(package,delivery,{}, {'uproject':str(self.root/'Project/CarlaUnreal.uproject')},output)
        self.assertFalse((self.root/'Project').exists())

    def test_cli_probe_reports_unready_as_nonzero_without_launching_tools(self):
        config=self.root/'config.json';config.write_text('{}',encoding='utf-8')
        report=self.root/'probe.json'
        done=subprocess.run([sys.executable,str(HERE/'cli.py'),'probe','--config',str(config),'--report',str(report)],
            capture_output=True,encoding='utf-8',timeout=15)
        self.assertEqual(done.returncode,2,done.stderr)
        self.assertFalse(P.load_json(report)['ready'])

    def test_reviewed_UV_transform_is_preserved_but_unknown_required_decoder_is_rejected(self):
        checker=P.module('content_glb_check',HERE.parent/'modeling_import.py')
        original=glb_fixture();size=struct.unpack_from('<I',original,12)[0]
        doc=json.loads(original[20:20+size]);binary=original[28+size:]+struct.pack('<6f',0,0,1,0,0,1)
        doc['buffers'][0]['byteLength']=len(binary)
        doc['bufferViews'].append({'buffer':0,'byteOffset':36,'byteLength':24})
        doc['accessors'].append({'bufferView':1,'componentType':5126,'type':'VEC2','count':3})
        doc['meshes'][0]['primitives'][0].update(material=0)
        doc['meshes'][0]['primitives'][0]['attributes']['TEXCOORD_0']=1
        doc.update(extensionsRequired=['KHR_texture_transform'],extensionsUsed=['KHR_texture_transform'],
            textures=[{}],materials=[{'pbrMetallicRoughness':{'baseColorTexture':{'index':0,'extensions':{
                'KHR_texture_transform':{'offset':[.1,.2],'rotation':.5,'scale':[2,2]}}}}}])
        def encode():
            raw=json.dumps(doc,allow_nan=False).encode();raw+=b' '*(-len(raw)%4)
            body=struct.pack('<II',len(raw),0x4E4F534A)+raw+struct.pack('<II',len(binary),0x004E4942)+binary
            return struct.pack('<4sII',b'glTF',2,len(body)+12)+body
        self.assertEqual(checker.inspect_glb(encode(),'obstacle')['meshes'],1)
        transform=doc['materials'][0]['pbrMetallicRoughness']['baseColorTexture']['extensions']['KHR_texture_transform']
        transform['texCoord']=1
        with self.assertRaisesRegex(ValueError,'UV-missing'):checker.inspect_glb(encode(),'obstacle')
        transform.pop('texCoord')
        doc['extensionsRequired'].append('KHR_draco_mesh_compression');doc['extensionsUsed'].append('KHR_draco_mesh_compression')
        with self.assertRaisesRegex(ValueError,'required-extension-needs-review'):checker.inspect_glb(encode(),'obstacle')

    def test_corrupt_glb_is_refused_before_writing_a_build_plan(self):
        package,delivery=package_fixture(self.root)
        with zipfile.ZipFile(package,'a') as archive:archive.writestr('../escape',b'bad')
        with self.assertRaisesRegex(ValueError,'package-layout-invalid'):
            P.plan_build(package,delivery,{'schemaVersion':'aw-hil.ue-asset-profile/1','kind':'obstacle'},
                         {'carlaRoot':str(CARLA)},self.root/'jobs')
        self.assertFalse((self.root/'jobs').exists())

    @unittest.skipUnless((CARLA/'Tools/carla_pack.py').is_file(),'Official content pack tool unavailable')
    def test_official_tool_actual_init_catalog_and_dry_cook_contract(self):
        tool=CARLA/'Tools/carla_pack.py'
        self.assertEqual(P.digest(tool),P.load_json(HERE/'upstream-lock.json')['sources']['pack']['sha256'])
        pack_root=self.root/'Packs'
        project=self.root/'Project/CarlaUnreal.uproject'
        common=['--project',str(project),'--root',str(pack_root)]
        def call(*argv):
            done=subprocess.run([sys.executable,str(tool),*argv],cwd=self.root,capture_output=True,
                encoding='utf-8',errors='replace',timeout=15)
            self.assertEqual(done.returncode,0,done.stdout+done.stderr)
            return done.stdout
        self.assertIn('0.2.0',call('--version'))
        call('init','AwhilFixture',*common,'--platform','Win64','--carla-version','1.0')
        plugin=pack_root/'AwhilFixture'
        self.assertTrue((plugin/'AwhilFixture.uplugin').is_file())
        catalog=self.root/'props.json';catalog.write_text(json.dumps({'Props':[{'Name':'Fixture',
            'Mesh':'/AwhilFixture/Static/Static/Fixture.Fixture','Size':'Medium'}]}),encoding='utf-8')
        call('add','AwhilFixture',*common,'--props',str(catalog))
        self.assertTrue((plugin/'Content/Config/PropParameters.json').is_file())
        # This marker is deliberately not a UE registry; dry-run only exercises
        # official argument construction, never claims a cook or native asset.
        base=self.root/'Releases/carla-1.0-Win64/Windows';base.mkdir(parents=True)
        (base/'AssetRegistry.bin').write_bytes(b'path-contract-fixture-not-native-registry')
        engine=self.root/'UE';engine.mkdir()
        line=call('build','AwhilFixture',*common,'--base',str(base.parent),'--engine',str(engine),
                  '--platform','Win64','--config','Shipping','--work',str(self.root/'cook'),
                  '--out',str(self.root/'out'),'--dry-run')
        for arg in ('RunUAT.bat','-skipbuild','-nocompileeditor','-TargetPlatform=Win64','-basedonreleaseversion=carla-1.0-Win64'):
            self.assertIn(arg,line)
        self.assertFalse(list(self.root.rglob('*.uasset')))
        self.assertFalse(list(self.root.rglob('*.pak')))


if __name__=='__main__':unittest.main()
