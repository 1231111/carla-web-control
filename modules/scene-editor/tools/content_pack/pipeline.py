"""Immutable admission for an isolated, release-pinned CARLA DLC build.

Readiness admits offline tools only, never a successful mount or Actor control.
"""
from __future__ import annotations
import hashlib
import gzip
import importlib.util
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tarfile
import zipfile

HERE = Path(__file__).resolve().parent
SHA = re.compile(r'^[0-9a-f]{64}$')
CONFIG_KEYS = {'carlaRoot','carlaSourceRoot','unrealRoot','uproject','releaseMetadata','releaseMetadataSha256',
    'runtimeVersionSha256','targetRuntimeReceipt','targetRuntimeReceiptSha256',
    'importAdapter','importAdapterSha256','blender','platform','configuration'}
PROJECT_DIRS = ('Config','Content','Plugins','Binaries','Source','Resources')
IGNORED_DIRS = {'.git','Saved','Intermediate','DerivedDataCache','__pycache__'}
MIN_FREE_BYTES = 20 * 1024**3


class BuildError(ValueError): pass


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


validate_candidate = module('awhil_content_modeling_import', HERE.parent/'modeling_import.py').validate_candidate


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def canonical(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs): raise BuildError('duplicate-json-field')
    return result


def load_json(path):
    return json.loads(Path(path).read_bytes(),object_pairs_hook=unique,
        parse_constant=lambda _: (_ for _ in ()).throw(BuildError('nonfinite-json-number')))


def linked(path):
    path = Path(path)
    return path.is_symlink() or bool(path.exists() and getattr(path.lstat(),'st_file_attributes',0)
        & getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0))


def allowed_project_file_link(path, project_root):
    """Copy CARLA/CarlaTools generated build-definition links as frozen bytes.

    It is copied as bytes into the isolated workspace; linked directories and all
    other links remain rejected so a project cannot redirect the build tree.
    """
    path = Path(path)
    root = Path(project_root)
    names = {'Definitions.def','Includes.def','Libraries.def','Options.def'}
    expected = root.parent.parent/'Build/Unreal'/path.name
    return (path.name in names and path.relative_to(root).as_posix() in {
            'Plugins/Carla/'+path.name,'Plugins/CarlaTools/'+path.name}
            and linked(path) and path.is_file() and not linked(expected)
            and not any(linked(p) for p in expected.parents)
            and path.resolve()==expected.absolute())


def file(path):
    return bool(path and Path(path).is_absolute() and Path(path).is_file() and not linked(path))


def inspect_base_metadata(path):
    """Inspect without extraction; only this exact archive is passed to UAT."""
    if not file(path): raise BuildError('missing:matching-base-release-metadata-Windows-AssetRegistry')
    registries, development, names, total = {}, {}, set(), 0
    with gzip.open(path,'rb') as compressed:
        with tarfile.open(fileobj=compressed,mode='r|') as archive:
            for entry in archive:
                rel = PurePosixPath(entry.name)
                total += entry.size
                if (rel.is_absolute() or '..' in rel.parts or '\\' in entry.name or ':' in entry.name
                        or rel.as_posix() in names or not (entry.isfile() or entry.isdir())
                        or total > 16*1024**3 or len(names)>=100_000):
                    raise BuildError('invalid-base-release-metadata-archive')
                names.add(rel.as_posix())
                store, windows = None, None
                if entry.isfile() and rel.name=='AssetRegistry.bin' and rel.parent.name=='Windows':
                    store, windows = registries, rel.parent
                elif (entry.isfile() and rel.name=='DevelopmentAssetRegistry.bin'
                        and rel.parent.name=='Metadata' and rel.parent.parent.name=='Windows'):
                    store, windows = development, rel.parent.parent
                if store is not None:
                    if entry.size<32: raise BuildError('empty-base-asset-registry')
                    store[windows] = {'path':rel.as_posix(),'bytes':entry.size,
                        'sha256':hashlib.file_digest(archive.extractfile(entry),'sha256').hexdigest()}
        # tar EOF precedes gzip's integrity trailer; a truncated/corrupt trailer
        # must fail before a plan can be admitted or a build directory allocated.
        tail = 0
        while block := compressed.read(1024*1024):
            tail += len(block)
            if tail>1024*1024 or block.strip(b'\0'):
                raise BuildError('invalid-base-metadata-trailing-data')
    if len(registries)!=1: raise BuildError('exactly-one-Windows-base-asset-registry-required')
    if set(development)!=set(registries):
        raise BuildError('matching-Windows-DevelopmentAssetRegistry-required')
    windows = next(iter(registries))
    return {'baseRelease':windows.parent.name,'registries':[registries[windows],development[windows]]}


def base_metadata(path):
    return inspect_base_metadata(path)['baseRelease']


def source_root(config):
    value = config.get('carlaSourceRoot') or config.get('carlaRoot')
    return Path(value) if value else None


def pack_tool(config):
    root = source_root(config)
    if root is None: raise BuildError('missing:CARLA-runtime-VERSION-and-official-pack-tool')
    return root/('Util/ContentPacks/carla_pack.py' if config.get('carlaSourceRoot') else 'Tools/carla_pack.py')


def capture_target_runtime(root):
    """Observe the real runtime on its host, without inventing a builder-side installation."""
    root = Path(root)
    version = root/'VERSION'
    stamp = next((p for p in (root/'BaseRelease',root/'CarlaUnreal/BaseRelease') if file(p)),None)
    executable = root/'CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe'
    if not file(version) or stamp is None or not file(executable):
        raise BuildError('missing:actual-target-runtime-VERSION-BaseRelease-and-shipping-executable')
    return {'schemaVersion':'aw-hil.carla-target-runtime/1','observedRoot':str(root),
        'versionText':version.read_bytes().decode('utf-8'),'versionSha256':digest(version),
        'baseRelease':stamp.read_text(encoding='utf-8').strip(),'platform':'Win64',
        'executable':{'path':executable.relative_to(root).as_posix(),'bytes':executable.stat().st_size,
            'sha256':digest(executable)},'engineVerified':False,'productionAccepted':False}


def target_runtime(config):
    receipt = config.get('targetRuntimeReceipt')
    if receipt:
        if config.get('carlaRoot') or not file(receipt) or Path(receipt).stat().st_size>64*1024:
            raise BuildError('target-runtime-requires-exactly-one-trusted-local-root-or-observation-receipt')
        if digest(receipt)!=config.get('targetRuntimeReceiptSha256'):
            raise BuildError('target-runtime-observation-receipt-digest-mismatch')
        value = load_json(receipt)
    elif config.get('carlaRoot'):
        value = capture_target_runtime(config['carlaRoot'])
    else:
        raise BuildError('missing:actual-target-runtime-or-pinned-observation-receipt')
    if (type(value) is not dict or set(value)!={'schemaVersion','observedRoot','versionText','versionSha256',
            'baseRelease','platform','executable','engineVerified','productionAccepted'}
            or value['schemaVersion']!='aw-hil.carla-target-runtime/1' or value['platform']!='Win64'
            or value['engineVerified'] is not False or value['productionAccepted'] is not False
            or type(value['versionText']) is not str or type(value['observedRoot']) is not str
            or not value['baseRelease'] or type(value['baseRelease']) is not str
            or hashlib.sha256(value['versionText'].encode('utf-8')).hexdigest()!=value['versionSha256']
            or not all(k in value['versionText'] for k in ('Carla git hash:','Content git hash:','UnrealEngine git hash:'))):
        raise BuildError('invalid-target-runtime-observation-receipt')
    executable = value['executable']
    if (type(executable) is not dict or set(executable)!={'path','bytes','sha256'}
            or executable['path']!='CarlaUnreal/Binaries/Win64/CarlaUnreal-Win64-Shipping.exe'
            or type(executable['bytes']) is not int or executable['bytes']<=0
            or type(executable['sha256']) is not str or not SHA.fullmatch(executable['sha256'])):
        raise BuildError('invalid-target-runtime-executable-observation')
    return value


def project_files(project, hashes=False):
    project = Path(project)
    if not file(project) or project.suffix.lower()!='.uproject': raise BuildError('missing:carla-uproject')
    root = project.parent
    def paths():
        yield project
        for directory in PROJECT_DIRS:
            start = root/directory
            if not start.exists(): continue
            for parent, dirs, files in os.walk(start,followlinks=False):
                dirs[:] = sorted(name for name in dirs if name not in IGNORED_DIRS)
                if linked(parent): raise BuildError('linked-project-directory:'+str(Path(parent).relative_to(root)))
                for name in dirs:
                    if linked(Path(parent)/name):
                        raise BuildError('linked-project-directory:'+str((Path(parent)/name).relative_to(root)))
                yield from (Path(parent)/name for name in sorted(files))
    result = {}
    for path in paths():
        if (linked(path) and not allowed_project_file_link(path,root)) or not path.is_file():
            raise BuildError('linked-or-invalid-project-file:'+str(path.relative_to(root)))
        result[path.relative_to(root).as_posix()] = {'bytes':path.stat().st_size,
            **({'sha256':digest(path)} if hashes else {})}
    for passed, error in (
        (any(p.startswith('Content/') and p.endswith('.uasset') for p in result),'real-project-Content-uassets'),
        (any(p.startswith('Binaries/Win64/') and p.endswith('.dll') for p in result),'compiled-CARLA-editor-binaries'),
        (any(p.startswith('Config/') for p in result),'project-configuration')):
        if not passed: raise BuildError('missing:'+error)
    return result


def probe_toolchain(config):
    config = config if type(config) is dict else {}
    checks, facts = [], {}
    def check(code, action):
        try:
            result = action()
            if result is False: raise BuildError(code)
            labels = {'fixed-config-shape':'受信构建配置字段已核对',
                'windows-platform-lock':'内容包目标平台锁定为 Win64','cook-target-lock':'Cook 配置锁定为 Shipping'}
            checks.append({'code':code,'passed':True,'detail':labels.get(code,str(result or 'passed'))})
        except (OSError,EOFError,ValueError,TypeError,KeyError,tarfile.TarError) as exc:
            checks.append({'code':code,'passed':False,'detail':str(exc)[:500]})
    check('fixed-config-shape',lambda:not (set(config)-CONFIG_KEYS))
    lock = load_json(HERE/'upstream-lock.json')
    def release():
        tool = pack_tool(config)
        if not file(tool):
            raise BuildError('missing:CARLA-runtime-VERSION-and-official-pack-tool')
        runtime = target_runtime(config)
        if digest(tool)!=lock['sources']['pack']['sha256']:
            raise BuildError('unapproved:official-pack-tool-digest')
        facts.update(carlaPackSha256=digest(tool),runtimeVersionSha256=runtime['versionSha256'],
            targetRuntime=runtime)
        if config.get('targetRuntimeReceipt'):facts['targetRuntimeReceiptSha256']=digest(config['targetRuntimeReceipt'])
        return 'locked official tool and observed target runtime identity; actual mount remains unverified'
    check('carla-1.0-release',release)
    ue = Path(config['unrealRoot']) if config.get('unrealRoot') else None
    def editor():
        if not ue or not all(file(ue/p) for p in ('Engine/Binaries/Win64/UnrealEditor-Cmd.exe',
                'Engine/Binaries/Win64/UnrealEditor.exe',
                'Engine/Build/BatchFiles/RunUAT.bat','Engine/Build/Build.version')):
            raise BuildError('missing:ue-commandlet')
        version = load_json(ue/'Engine/Build/Build.version')
        if (version.get('MajorVersion'),version.get('MinorVersion'))!=(5,8):
            raise BuildError('unsupported:UE-version-must-be-5.8')
        files = project_files(config.get('uproject',''))
        facts.update(projectBytes=sum(r['bytes'] for r in files.values()),projectFileCount=len(files),
            ueBuildVersionSha256=digest(ue/'Engine/Build/Build.version'),
            ueVersion='.'.join(str(version[k]) for k in ('MajorVersion','MinorVersion','PatchVersion')))
        return 'UE5.8 Editor/UAT, compiled CARLA project and nonempty Content found'
    check('ue-editor-uat-project',editor)
    def base():
        metadata = inspect_base_metadata(config.get('releaseMetadata'))
        release = metadata['baseRelease']
        if (digest(config['releaseMetadata'])!=config.get('releaseMetadataSha256') or
                facts.get('runtimeVersionSha256')!=config.get('runtimeVersionSha256')):
            raise BuildError('base-metadata-and-runtime-require-explicit-digest-pins')
        if (facts.get('targetRuntime') or {}).get('baseRelease')!=release:
            raise BuildError('metadata-base-release-does-not-match-target-runtime')
        facts.update(baseRelease=release,releaseMetadataSha256=digest(config['releaseMetadata']),
            baseRegistries=metadata['registries'])
        return 'pinned archive has both registries and target BaseRelease agrees; native compatibility remains unverified'
    check('exact-base-release-metadata',base)
    def adapter():
        path = config.get('importAdapter')
        if (not file(path) or Path(path).resolve()!=(HERE/'ue_adapter.py').resolve() or
                digest(path)!=config.get('importAdapterSha256')):
            raise BuildError('missing:reviewed-bundled-UE-semantic-adapter')
        for name in ('walker','prop'):
            row = lock['sources'][name]
            upstream = source_root(config)
            source = upstream/row['path'] if upstream else None
            if not file(source) or digest(source)!=row['sha256']:
                raise BuildError('missing-or-modified:upstream-'+name+'-editor-script')
        return 'bundled and upstream semantic adapters locked by digest'
    check('semantic-asset-import-adapter',adapter)
    def blender():
        pin = load_json(HERE.parent/'blender/blender-lock.json')
        if not file(config.get('blender')) or digest(config['blender'])!=pin['executableSha256']:
            raise BuildError('missing-or-modified:locked-Blender-4.5.18-LTS')
        facts['blenderSha256'] = pin['executableSha256']
        return 'locked Blender executable found'
    check('blender-executable',blender)
    check('windows-platform-lock',lambda:config.get('platform')=='Win64')
    check('cook-target-lock',lambda:config.get('configuration')=='Shipping')
    return {'schemaVersion':'aw-hil.carla-build-toolchain/1','checks':checks,'ready':all(r['passed'] for r in checks),
        'targetCarlaVersion':'1.0','targetPlatform':'Win64',**facts,'engineVerified':False,'productionAccepted':False}


def profile_blockers(profile, manifest, report, package_sha):
    if type(profile) is not dict: return ['missing:reviewed-type-import-profile']
    reasons, kind = [], manifest['type']
    if profile.get('schemaVersion')!='aw-hil.ue-asset-profile/1' or profile.get('kind')!=kind:
        reasons.append('profile-schema-or-kind-mismatch')
    if profile.get('approvedAssetSha256')!=package_sha: reasons.append('profile-must-pin-exact-published-package')
    if not isinstance(profile.get('blueprintId'),str) or not re.fullmatch(r'[A-Za-z0-9_.-]{3,128}',profile['blueprintId']):
        reasons.append('explicit-native-blueprint-ID-required')
    scale = profile.get('importScale')
    if type(scale) not in (int,float) or not math.isfinite(scale) or scale!=1:
        reasons.append('meter-to-UE-import-scale-must-be-one')
    if not isinstance(profile.get('collisionAnchor'),str) or not profile['collisionAnchor']:
        reasons.append('explicit-collision-anchor-required')
    key = {'vehicle':'Vehicles','person':'Walkers','traffic-light':'Blueprints','obstacle':'Props','building':'Props'}[kind]
    catalog = profile.get('catalog')
    if (type(catalog) is not dict or set(catalog)!={key} or type(catalog[key]) is not list
            or len(catalog[key])!=1 or type(catalog[key][0]) is not dict):
        reasons.append('one-reviewed-native-catalog-entry-required')
    elif any(k in catalog[key][0] for k in ('Class','Path','Mesh')):
        reasons.append('native-path-must-come-from-UE-readback')
    bones = set(report.get('bones') or [])
    if kind in ('vehicle','person'):
        if not bones: reasons.append('source-has-no-skeletal-rig')
        if not all(isinstance(profile.get(k),str) and profile[k] for k in ('donorBlueprint','expectedCdoClass','meshComponent')):
            reasons.append('explicit-donor-class-and-mesh-component-required')
        if profile.get('sourceRigEvidenceSha256')!=canonical(report):
            reasons.append('source-specific-rig-review-evidence-required')
    if kind=='vehicle':
        wheels = profile.get('wheelBones') or {}
        if (set(wheels)!={'FL','FR','RL','RR'} or len(set(wheels.values()))!=4 or not set(wheels.values())<=bones):
            reasons.append('four-skin-bound-wheel-bones-required')
        if not profile.get('vehicleMovementComponent'): reasons.append('explicit-vehicle-movement-component-required')
        source_wheels = (report.get('semanticMap') or {}).get('wheels') or {}
        if (set(source_wheels)!={'FL','FR','RL','RR'} or
                any(wheels.get(key)!=value.get('bone') for key,value in source_wheels.items()) or
                profile.get('wheelMeshes')!={key:value.get('mesh') for key,value in source_wheels.items()}):
            reasons.append('UE-wheel-bone-and-mesh-mappings-must-match-reviewed-source')
    if kind=='person' and not profile.get('skeleton'): reasons.append('CARLA-shared-pedestrian-skeleton-required')
    if kind=='traffic-light':
        contract, bindings = profile.get('lampContract') or {}, profile.get('meshBindings') or {}
        components = contract.get('components') or {}
        if (set(components)!={'red','yellow','green'} or len(set(components.values()))!=3
                or not set(components.values())<=bindings.keys() or not set(bindings.values())<=set(report.get('parts') or [])
                or len(contract.get('stateMethods') or [])!=3 or not all(profile.get(k) for k in ('donorBlueprint','expectedCdoClass'))):
            reasons.append('independent-source-lamp-surfaces-and-native-state-methods-required')
    return reasons


def plan_build(package, delivery, profile, config, output):
    # Invalid candidate bytes may not even allocate a build directory.
    package, output = Path(package).resolve(), Path(output).absolute()
    candidate = validate_candidate(package,delivery=delivery)
    with zipfile.ZipFile(package) as archive:
        manifest, report = (json.loads(archive.read(name),object_pairs_hook=unique) for name in ('manifest.json','report.json'))
    reasons = profile_blockers(profile,manifest,report,candidate['packageSha256'])
    toolchain = probe_toolchain(config)
    if config.get('uproject'):
        project_root = Path(config['uproject']).resolve().parent
        if output.is_relative_to(project_root) or project_root.is_relative_to(output):
            raise BuildError('build-workspace-must-be-disjoint-from-original-project')
    reasons += [r['detail'] for r in toolchain['checks'] if not r['passed']]
    inputs = {'packagePath':str(package),'packageSha256':candidate['packageSha256'],
        'deliveryPath':str(Path(delivery).resolve()) if delivery else None,
        'deliverySha256':candidate['deliverySha256'],'profile':profile,'config':config}
    existing = output/'build-plan.json'
    if existing.exists():
        plan = load_json(existing)
        if plan.get('inputs')!=inputs or canonical({k:v for k,v in plan.items() if k!='planSha256'})!=plan.get('planSha256'):
            raise BuildError('immutable-plan-already-exists-with-different-inputs')
        return {**plan,'planPath':str(existing)}
    files = project_files(config['uproject'],hashes=True) if toolchain['ready'] and not reasons else {}
    if linked(output) or any(linked(p) for p in output.parents): raise BuildError('linked-job-directory')
    ancestor = next(p for p in (output,*output.parents) if p.exists())
    if files and shutil.disk_usage(ancestor).free < sum(r['bytes'] for r in files.values())+MIN_FREE_BYTES:
        reasons.append('insufficient-disk-for-isolated-project-and-20GiB-cook-reserve')
    implementation = {name:digest(HERE/name) for name in ('pipeline.py','executor.py','prepare_blender.py',
        'ue_adapter.py','log_driver.py','upstream-lock.json')}
    implementation['tool_process.py'] = digest(HERE.parents[1]/'api/app/tool_process.py')
    plan = {'schemaVersion':'aw-hil.carla-content-build-plan/1','status':'BLOCKED' if reasons else 'READY',
        'inputs':inputs,'candidate':candidate,'toolchain':toolchain,'projectFiles':files,
        'implementation':implementation,
        'blockedReasons':reasons,'writeStarted':False,'engineVerified':False,'productionAccepted':False}
    plan['planSha256'] = canonical(plan)
    output.mkdir(parents=True,exist_ok=True)
    with existing.open('x',encoding='utf-8') as stream: json.dump(plan,stream,ensure_ascii=False,indent=2,allow_nan=False)
    return {**plan,'planPath':str(existing)}


def execute_build(plan_path, cancel_event=None):
    return module('awhil_content_executor',HERE/'executor.py').execute_build(plan_path,cancel_event)
