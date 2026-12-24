"""Managed offline build lifecycle. No CARLA RPC or base-project mutation."""
from __future__ import annotations
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
import zipfile

import importlib.util
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('awhil_build_admission', HERE/'pipeline.py')
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)
owner = P.module('awhil_content_process_owner', HERE.parents[1]/'api/app/tool_process.py')


def write(path, value, exclusive=False):
    if exclusive:
        with path.open('x', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.flush(); os.fsync(stream.fileno())
    else:
        temp = path.with_suffix('.tmp')
        with temp.open('w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.flush(); os.fsync(stream.fileno())
        temp.replace(path)


@contextmanager
def editor_plugin_descriptor(path):
    """Mount only the isolated plugin for the editor; restore exact authored bytes."""
    original = path.read_bytes()
    document = P.load_json(path)
    if document.get('ExplicitlyLoaded') is not True:
        raise PhaseError('authored-plugin-must-be-explicitly-loaded')
    try:
        write(path, {**document, 'ExplicitlyLoaded':False, 'EnabledByDefault':False})
        yield
    finally:
        temp = path.with_suffix('.restore.tmp')
        with temp.open('xb') as stream:
            stream.write(original)
            stream.flush(); os.fsync(stream.fileno())
        temp.replace(path)


class PhaseError(RuntimeError):
    def __init__(self, message, status='FAILED'):
        super().__init__(message)
        self.status = status


class Build:
    def __init__(self, root, plan, cancelled):
        self.root, self.plan, self.cancelled = root, plan, cancelled
        self.config, self.profile = plan['inputs']['config'], plan['inputs']['profile']
        self.status = {'schemaVersion':'aw-hil.carla-content-execution/1','status':'RUNNING',
            'planSha256':plan['planSha256'],'startedAt':time.time(),'phases':[],
            'engineVerified':False,'productionAccepted':False}
        # Creation is the durable no-reexecution boundary. A surviving RUNNING
        # record after restart is UNKNOWN and can only be investigated.
        write(root/'execution.json',self.status,exclusive=True)

    def check_cancel(self):
        if self.cancelled.is_set(): raise PhaseError('content-build-cancelled','CANCELLED')

    def phase(self, name, argv, cwd, extra_env=None, timeout=300):
        self.check_cancel()
        for implementation_name, expected in self.plan['implementation'].items():
            target = (HERE.parents[1]/'api/app/tool_process.py' if implementation_name=='tool_process.py'
                else HERE/implementation_name)
            if P.digest(target)!=expected: raise PhaseError('build-implementation-changed:'+implementation_name)
        folder = self.root/'phases'/name
        folder.mkdir(parents=True,exist_ok=False)
        environment = {key:os.environ[key] for key in ('PATH','SystemRoot','TEMP','TMP',
            'USERPROFILE','APPDATA','LOCALAPPDATA','ProgramFiles','ProgramFiles(x86)','COMSPEC') if key in os.environ}
        environment.update(extra_env or {})
        environment['PYTHONUTF8'] = '1'
        path = folder/'phase.json'
        write(path,{'argv':[str(a) for a in argv],'cwd':str(cwd),'env':environment},exclusive=True)
        row = {'name':name,'status':'RUNNING','path':str(folder.relative_to(self.root))}
        self.status['phases'].append(row)
        write(self.root/'execution.json',self.status)
        result = asyncio.run(owner.run_process([sys.executable,str(HERE/'log_driver.py'),'--phase',str(path)],
            cwd=self.root,timeout=timeout,cancel_event=self.cancelled,max_output=64*1024,env=environment))
        write(folder/'process.json',result,exclusive=True)
        row.update(status=result['status'],exitCode=result.get('exitCode'),cleanupConfirmed=result.get('cleanupConfirmed'))
        write(self.root/'execution.json',self.status)
        if result.get('cleanupConfirmed') is not True:
            raise PhaseError('process-tree-cleanup-unconfirmed:'+name,'UNKNOWN')
        if result['status']=='cancelled': raise PhaseError('content-build-cancelled:'+name,'CANCELLED')
        if result['status']!='ran' or result.get('exitCode')!=0:
            raise PhaseError('tool-phase-failed:'+name+'; see phases/'+name+'/stderr.log')

    def run(self):
        cfg, plan = self.config, self.plan
        self.check_cancel()
        probe = P.probe_toolchain(cfg)
        if probe!=plan['toolchain'] or not probe['ready']:
            raise PhaseError('toolchain-changed-since-immutable-plan')
        original = Path(cfg['uproject'])
        files = P.project_files(original,hashes=True)
        if files!=plan['projectFiles']: raise PhaseError('base-project-changed-since-plan')
        if shutil.disk_usage(self.root).free < sum(r['bytes'] for r in files.values())+P.MIN_FREE_BYTES:
            raise PhaseError('insufficient-disk-for-isolated-project-and-cook')
        project_root = self.root/'project'
        for name, facts in files.items():
            self.check_cancel()
            target = project_root/name
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(original.parent/name,target)
            if P.digest(target)!=facts['sha256']: raise PhaseError('project-copy-digest-mismatch:'+name)
        project = project_root/original.name
        package = Path(plan['inputs']['packagePath'])
        candidate = P.validate_candidate(package,delivery=plan['inputs']['deliveryPath'])
        if candidate!=plan['candidate']: raise PhaseError('published-candidate-changed-since-plan')
        source_dir = self.root/'source'
        source_dir.mkdir()
        with zipfile.ZipFile(package) as archive:
            for name in ('source.blend','manifest.json','report.json'):
                (source_dir/name).write_bytes(archive.read(name))
        source = source_dir/'source.blend'
        manifest = P.load_json(source_dir/'manifest.json')
        report = P.load_json(source_dir/'report.json')
        reasons = P.profile_blockers(self.profile,manifest,report,candidate['packageSha256'])
        if reasons: raise PhaseError(';'.join(reasons))
        prep_job = self.root/'prepare-job.json'
        fbx, prep_result = self.root/'prepared.fbx', self.root/'prepare-readback.json'
        write(prep_job,{'source':str(source),'sourceSha256':P.digest(source),'fbx':str(fbx),
            'profile':self.profile,'kind':candidate['kind'],'result':str(prep_result)},exclusive=True)
        self.phase('01-blender-prepare',[cfg['blender'],'--background','--factory-startup','--disable-autoexec',
            '--python-exit-code','1','--python',str(HERE/'prepare_blender.py'),'--',str(prep_job)],self.root)
        prepared = P.load_json(prep_result)
        if (prepared.get('passed') is not True or prepared.get('sourceSha256')!=P.digest(source)
                or prepared.get('fbxSha256')!=P.digest(fbx)):
            raise PhaseError('prepared-FBX-readback-not-verified')
        pack_name = 'Awhil_'+candidate['packageSha256'][:32]
        tool = P.pack_tool(cfg)
        packs_root = project_root/'Plugins/Packs'
        common = ['--project',str(project),'--root',str(packs_root)]
        self.phase('02-plugin-init',[sys.executable,tool,'init',pack_name,*common,
            '--platform','Win64','--carla-version','1.0'],self.root)
        project_doc = P.load_json(project)
        plugins = project_doc.setdefault('Plugins',[])
        # Packs stay absent from the project descriptor. Only the particular
        # editor invocation and official DLC cooker enable their mountpoint.
        if any(row['Name']==pack_name for row in plugins):
            raise PhaseError('content-pack-must-not-be-in-project-descriptor')
        for name in ('PythonScriptPlugin','EditorScriptingUtilities'):
            existing = next((r for r in plugins if r['Name']==name),None)
            if existing: existing['Enabled']=True
            else: plugins.append({'Name':name,'Enabled':True})
        write(project,project_doc)
        lock = P.load_json(HERE/'upstream-lock.json')
        tools = {key:{'path':str(P.source_root(cfg)/row['path']),'lockedSha256':row['sha256']}
            for key,row in lock['sources'].items() if key in ('walker','prop')}
        full_editor = candidate['kind'] in ('vehicle','person')
        job = {'action':'import','kind':candidate['kind'],'packageSha256':candidate['packageSha256'],
            'packName':pack_name,'fbx':str(fbx),'fbxSha256':prepared['fbxSha256'],'profile':self.profile,'tools':tools,
            'collisionFbx':prepared.get('collisionFbx'),'collisionFbxSha256':prepared.get('collisionFbxSha256'),
            'result':str(self.root/'ue-import.json'),'expectedDimensionsM':prepared['visualDimensionsM'],
            'editorMode':'full-editor' if full_editor else 'commandlet'}
        job_path = self.root/'ue-job.json'
        write(job_path,job,exclusive=True)
        editor = Path(cfg['unrealRoot'])/'Engine/Binaries/Win64'/('UnrealEditor.exe' if full_editor else 'UnrealEditor-Cmd.exe')
        python_args = (['-ExecutePythonScript='+cfg['importAdapter']] if full_editor else
            ['-run=pythonscript','-script='+cfg['importAdapter']])
        argv = [editor,project,*python_args,'-EnablePlugins='+pack_name,
            '-unattended','-nop4','-nosplash','-nullrhi','-NoSound','-NoLiveCoding','-UTF8Output']
        descriptor = packs_root/pack_name/(pack_name+'.uplugin')
        with editor_plugin_descriptor(descriptor):
            self.phase('03-ue-import',argv,project_root,{'AWHIL_CONTENT_JOB':str(job_path)},timeout=1800)
        imported = P.load_json(Path(job['result']))
        if (imported.get('status')!='IMPORTED' or imported.get('packageSha256')!=candidate['packageSha256']
                or not imported.get('catalog')): raise PhaseError('UE-import-produced-no-verified-native-catalog')
        job.update(action='verify',expected=imported,result=str(self.root/'ue-readback.json'))
        verify_job = self.root/'ue-verify-job.json'
        write(verify_job,job,exclusive=True)
        with editor_plugin_descriptor(descriptor):
            self.phase('04-ue-fresh-readback',argv,project_root,{'AWHIL_CONTENT_JOB':str(verify_job)},timeout=900)
        verified = P.load_json(Path(job['result']))
        if (verified.get('status')!='VERIFIED' or verified.get('packageSha256')!=candidate['packageSha256']
                or verified.get('catalog')!=imported['catalog']): raise PhaseError('fresh-UE-readback-failed')
        catalog = self.root/'native-catalog.json'
        write(catalog,verified['catalog'],exclusive=True)
        flag = {'vehicle':'--vehicles','person':'--walkers','traffic-light':'--blueprints',
            'obstacle':'--props','building':'--props'}[candidate['kind']]
        self.phase('05-native-catalog',[sys.executable,tool,'add',pack_name,*common,flag,catalog],self.root)
        self.phase('06-uat-cook',[sys.executable,tool,'build',pack_name,*common,
            '--base',cfg['releaseMetadata'],'--engine',cfg['unrealRoot'],'--platform','Win64',
            '--config','Shipping','--work',self.root/'cook','--out',self.root/'output'],self.root,timeout=7200)
        archives = list((self.root/'output').glob('*.tar.gz'))
        if len(archives)!=1: raise PhaseError('exactly-one-cooked-archive-required')
        archive = archives[0]
        self.phase('07-archive-verify',[sys.executable,tool,'verify',archive],self.root)
        # This proves manifest stamps only; the native runtime must still mount,
        # read back the exact blueprint and qualify this archive separately.
        target_args = ['--server',cfg['carlaRoot']] if cfg.get('carlaRoot') else []
        self.phase('08-target-stamp-check',[sys.executable,tool,'inspect',archive,*target_args,'--json'],self.root)
        inspection = P.load_json(self.root/'phases/08-target-stamp-check/stdout.log')
        if cfg.get('carlaRoot') and inspection.get('server',{}).get('compatible') is not True:
            raise PhaseError('cooked-pack-does-not-match-target-runtime-release')
        cooked_manifest = inspection['manifest']
        if (cooked_manifest['name']!=pack_name or cooked_manifest['platform']!='Win64'
                or cooked_manifest['carla_version']!='1.0' or cooked_manifest['base_release']!=probe['baseRelease']):
            raise PhaseError('cooked-manifest-identity-mismatch')
        if P.project_files(original,hashes=True)!=files: raise PhaseError('original-project-changed-during-build')
        if P.digest(package)!=candidate['packageSha256']: raise PhaseError('original-published-package-changed-during-build')
        # Digest must refer to the exact archived bytes, never reserialized JSON.
        import tarfile
        with tarfile.open(archive,'r:gz') as pack:
            members = [r for r in pack if r.isfile() and r.name==pack_name+'/carla-pack.json']
            if len(members)!=1: raise PhaseError('cooked-manifest-member-missing')
            import hashlib
            manifest_sha = hashlib.sha256(pack.extractfile(members[0]).read()).hexdigest()
        return {'packArchive':str(archive),'packArchiveSha256':P.digest(archive),'packName':pack_name,
            'packVersion':cooked_manifest['version'],'manifestSha256':manifest_sha,'baseRelease':cooked_manifest['base_release'],
            'expectedBlueprintIds':[self.profile['blueprintId']],'ueReadbackSha256':P.digest(Path(job['result'])),
            'targetRuntimeIdentitySha256':P.canonical(probe['targetRuntime']),
            'engineVerified':False,'productionAccepted':False}


def execute_build(plan_path, cancel_event=None):
    result = {'engineVerified':False,'productionAccepted':False}
    try:
        path = Path(plan_path)
        if not P.file(path): raise P.BuildError('trusted-build-plan-missing')
        plan = P.load_json(path)
        if P.canonical({k:v for k,v in plan.items() if k!='planSha256'})!=plan.get('planSha256'):
            raise P.BuildError('plan-envelope-was-modified')
        if plan.get('status')!='READY': return {**result,'status':'BLOCKED','error':'build-plan-admission-blocked'}
        previous = path.parent/'execution.json'
        if previous.exists():
            row = P.load_json(previous)
            if row.get('planSha256')!=plan['planSha256']: raise P.BuildError('execution-plan-mismatch')
            if row.get('status')=='RUNNING':
                return {**result,'status':'UNKNOWN','error':'original-execution-in-progress-or-interrupted; never reexecuted'}
            return row
        build = Build(path.parent,plan,cancel_event or threading.Event())
        try:
            build.status.update(status='SUCCEEDED',result=build.run())
        except Exception as exc:
            build.status.update(status=getattr(exc,'status','FAILED'),error=str(exc)[:1000])
        build.status['finishedAt'] = time.time()
        write(previous,build.status)
        if build.status['status']=='SUCCEEDED': write(path.parent/'build-receipt.json',build.status,exclusive=True)
        return build.status
    except (OSError,ValueError,TypeError,KeyError) as exc:
        return {**result,'status':'FAILED','error':str(exc)[:1000]}
