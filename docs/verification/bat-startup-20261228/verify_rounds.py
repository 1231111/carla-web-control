import hashlib,json,os,subprocess,time
from pathlib import Path
from deploy.windows import carla_gateway as g, launcher_runtime as r
root=Path.cwd(); state=Path(os.environ['LOCALAPPDATA'])/'AI-STAR/runtime'; out=Path(os.environ['TEMP'])/'aw-hil-bat-startup-live'
ports=(2000,6379,5173,8010,8000,8001,18101,18102,18107,18106)
baseline=json.loads((Path(os.environ['TEMP'])/'aw-hil-startup-restart-live/before.json').read_bytes())
sources=['start_all.bat','deploy/windows/carla_gateway.py','deploy/windows/carla_version_switch.py','deploy/windows/exam_services.py','deploy/windows/platform_services.py']
locks={p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in sources}
def snapshot():
    hashes={k:{'total':len(baseline[k]),'differences':[p for p,h in baseline[k].items() if not Path(p).is_file() or hashlib.sha256(Path(p).read_bytes()).hexdigest()!=h]} for k in ('history','protected')}
    native=g.probe_native(state,'1.0',persist=False)
    script="import carla,json; c=carla.Client('127.0.0.1',2000);c.set_timeout(5);w=c.get_world();a=w.get_actors();print(json.dumps({'worldId':str(w.id),'async':not w.get_settings().synchronous_mode,'vehicles':len(a.filter('vehicle.*')),'walkers':len(a.filter('walker.*')),'sensors':len(a.filter('sensor.*'))}))"
    actors=json.loads(subprocess.check_output([str(g.client_python(state,'1.0')),'-I','-c',script],timeout=20,text=True))
    return {'ports':{str(p):sorted(r.port_owners(p)) for p in ports},'native':native,'actors':actors,'hashes':hashes}
def invoke(args,name):
    begin=time.monotonic()
    with (out/(name+'.log')).open('wb') as log:
        code=subprocess.run([os.environ['ComSpec'],'/d','/c','call',str(root/'start_all.bat'),*args],cwd=root,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,timeout=900).returncode
    return {'exitCode':code,'seconds':round(time.monotonic()-begin,3),'log':str(out/(name+'.log'))}
result={'productionAccepted':False,'sourceLock':locks,'rounds':[]}
for number in (1,2):
    before=snapshot(); (out/f'round{number}-before.json').write_text(json.dumps(before,indent=2),encoding='utf8')
    start=invoke(['--no-browser','--carla-version','1.0'],f'round{number}')
    after=snapshot()
    check=invoke(['--check','--no-browser','--carla-version','1.0'],f'round{number}-check')
    checked=snapshot()
    current={p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in sources}
    application=[p for p in ports if p not in (2000,6379)]
    checks={'startupExitZero':start['exitCode']==0,'checkExitZero':check['exitCode']==0,
      'allEightPidsChanged':all(len(before['ports'][str(p)])==len(after['ports'][str(p)])==1 and before['ports'][str(p)]!=after['ports'][str(p)] for p in application),
      'carlaRedisPreserved':all(before['ports'][str(p)]==after['ports'][str(p)] for p in (2000,6379)),
      'checkPreservesAllPids':after['ports']==checked['ports'],
      'sameWorldAsync':before['actors']['worldId']==after['actors']['worldId']==checked['actors']['worldId'] and after['actors']['async'] and checked['actors']['async'],
      'noParticipantsCreated':all(x['actors'][k]==0 for x in (before,after,checked) for k in ('vehicles','walkers','sensors')),
      'historyAndCredentialsUnchanged':all(not x['hashes'][k]['differences'] for x in (before,after,checked) for k in ('history','protected')),
      'sourceUnchanged':current==locks}
    row={'number':number,'start':start,'check':check,'before':before,'after':after,'checked':checked,'checks':checks,'passed':all(checks.values()),'drain':json.loads((state/'last-gateway-drain.json').read_bytes()),'restart':json.loads((state/'last-service-restart.json').read_bytes())}
    result['rounds'].append(row);(out/'two-round-results.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps({'round':number,'passed':row['passed'],'checks':checks,'startSeconds':start['seconds']}),flush=True)
    if not row['passed']:raise SystemExit(1)
print('Two actual BAT restarts and read-only checks passed.',flush=True)
