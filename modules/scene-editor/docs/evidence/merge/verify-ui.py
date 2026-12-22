from pathlib import Path
import os,sys,json,socket,subprocess,tempfile,threading,time
ROOT=Path('C:/Users/abc/.codex/scene-authoring-program/merge-best-20261222')
HOME=Path('D:/AI-STAR v1/carla-web-control')
EVIDENCE=ROOT/'modules/scene-editor/docs/evidence/merge'/('ui-'+time.strftime('%Y%m%dT%H%M%S',time.gmtime()))
EVIDENCE.mkdir(exist_ok=True,parents=True)
if len(sys.argv)>1 and sys.argv[1]=='--platform':
    base=Path(sys.argv[2])
    for key,folder in [('AW_HIL_MANAGEMENT_DIR','management'),('AW_HIL_SCENARIO_DIR','scenarios'),('AW_HIL_REPLAY_DIR','replays'),('AW_HIL_EVALUATION_DIR','evaluations'),('AW_HIL_DATA_CENTER_DIR','data-center'),('AW_HIL_ACTOR_ASSET_DIR','assets')]:os.environ[key]=str(base/folder)
    sys.path.insert(0,str(ROOT/'services/platform-api'))
    from app.main import app
    import uvicorn
    sock=socket.socket();sock.bind(('127.0.0.1',0))
    Path(sys.argv[3]).write_text(json.dumps({'port':sock.getsockname()[1]}))
    uvicorn.Server(uvicorn.Config(app,log_level='warning',access_log=False)).run(sockets=[sock]);sys.exit()
import httpx,uvicorn
with tempfile.TemporaryDirectory(prefix='merge-ui-')as work:
    ready=Path(work)/'ready.json';out=(EVIDENCE/'ui-platform.log').open('w',encoding='utf-8')
    process=subprocess.Popen([str(HOME/'.venv312/Scripts/python.exe'),__file__,'--platform',work,str(ready)],stdout=out,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    server=thread=sock=None
    try:
        end=time.monotonic()+40
        while not ready.exists():
            if process.poll() is not None or time.monotonic()>end:raise RuntimeError('platform startup failed')
            time.sleep(.05)
        platform='http://127.0.0.1:'+str(json.loads(ready.read_text())['port'])
        with httpx.Client(base_url=platform,timeout=15)as client:
            end=time.monotonic()+30
            while True:
                try:
                    if client.get('/api/v1/scenarios').status_code==200:break
                except httpx.HTTPError:pass
                if time.monotonic()>end:raise RuntimeError('platform health failed')
                time.sleep(.1)
        sys.path.insert(0,str(ROOT/'modules/scene-editor/api'))
        os.environ.update(PLATFORM_API_URL=platform,SCENE_EDITOR_STATIC_DIR=str(ROOT/'modules/scene-editor/web/dist'),SCENE_EDITOR_UPSTREAM_TIMEOUT='15',SCENE_EDITOR_ROADGEN_HOME='C:/Users/abc/.codex/scene-authoring-program/tools/roadgen-0.47.3-dev.3',SCENE_EDITOR_BLENDER='C:/Users/abc/.codex/scene-authoring-program/tools/blender-4.5.18-windows-x64/blender.exe',NO_PROXY='127.0.0.1,localhost')
        from app.main import app as api
        from app.site import app
        @api.middleware('http')
        async def isolated_test_identity(request,call_next):
            # Test boundary only; the application has no anonymous-admin fallback.
            if request.url.path.startswith('/api/'):
                request.scope['headers']=[(k,v)for k,v in request.scope['headers']if k.lower()!=b'x-aw-user']+[(b'x-aw-user',b'admin')]
            return await call_next(request)
        sock=socket.socket();sock.bind(('127.0.0.1',0));origin='http://127.0.0.1:'+str(sock.getsockname()[1])
        server=uvicorn.Server(uvicorn.Config(app,log_level='warning',access_log=False));thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);thread.start()
        end=time.monotonic()+20
        while not server.started:
            if not thread.is_alive()or time.monotonic()>end:raise RuntimeError('editor startup failed')
            time.sleep(.05)
        env=os.environ.copy();env['MERGE_ORIGIN']=origin;env['MERGE_EVIDENCE']=str(EVIDENCE)
        subprocess.run(['node',str(Path(__file__).with_suffix('.cjs'))],env=env,check=True,timeout=420)
        print('PASS isolated real platform + editor; no CARLA calls')
    finally:
        if server:server.should_exit=True
        if thread:thread.join(timeout=10)
        if sock:sock.close()
        process.terminate()
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
        out.close()
