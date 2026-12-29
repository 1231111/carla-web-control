@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
rem All startup sequencing, commands, stop policy and polling live in this BAT.
rem Embedded PowerShell blocks are single OS operations, not a second launcher.
if "%~1"=="--locked" goto :locked
set "START_ENTRY=%~f0"
for %%D in ("%~dp0.") do set "START_ROOT=%%~fD"
set "START_STATE=%LOCALAPPDATA%\AI-STAR\runtime"
set "START_MODE=carla"
set "START_CHECK=0"
set "START_BROWSER=1"
set "START_EXAM=1"
set "START_REBUILD=0"
set "START_RESTORE="
set "START_SWITCH_REQUESTED=0"
set "START_ENGINE_SWITCH=0"
set "START_CARRY_EGO="
set "START_VERSION=%CARLA_VERSION%"
set "START_RENDER=%CARLA_RENDER_PROFILE%"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONPATH=%START_ROOT%\deploy\windows"
:arguments
if "%~1"=="" goto :validate
if /i "%~1"=="--help" goto :help
if /i "%~1"=="-h" goto :help
if /i "%~1"=="carla" (set "START_MODE=carla"& shift& goto :arguments)
if /i "%~1"=="carla-only" (set "START_MODE=carla-only"& shift& goto :arguments)
if /i "%~1"=="--check" (set "START_CHECK=1"& shift& goto :arguments)
if /i "%~1"=="--no-browser" (set "START_BROWSER=0"& shift& goto :arguments)
if /i "%~1"=="--workstation" (set "START_EXAM=0"& shift& goto :arguments)
if /i "%~1"=="--rebuild-scene-editor" (set "START_REBUILD=1"& shift& goto :arguments)
if /i "%~1"=="--switch-version" (set "START_SWITCH_REQUESTED=1"& shift& goto :arguments)
if /i "%~1"=="--carla-version" goto :arg_version
if /i "%~1"=="--render" goto :arg_render
if /i "%~1"=="--restore-ego" goto :arg_restore
if /i "%~1"=="--spectator" goto :arg_spectator
goto :bad_arguments
:arg_version
if "%~2"=="" goto :bad_arguments
set "START_VERSION=%~2"
shift
shift
goto :arguments
:arg_render
if "%~2"=="" goto :bad_arguments
set "START_RENDER=%~2"
shift
shift
goto :arguments
:arg_restore
if defined START_RESTORE goto :bad_arguments
set "START_EXAM=0"
set "START_RESTORE=last"
shift
if /i "%~1"=="last" (shift& goto :arguments)
if /i "%~1"=="model3" (set "START_RESTORE=model3"& shift& goto :arguments)
if /i "%~1"=="patrol" (set "START_RESTORE=patrol"& shift& goto :arguments)
goto :arguments
:arg_spectator
if defined START_RESTORE goto :bad_arguments
set "START_RESTORE=spectator"
shift
goto :arguments
:validate
if "%START_VERSION%"=="1" set "START_VERSION=1.0"
if "%START_VERSION%"=="2" set "START_VERSION=0.9"
if "%START_VERSION%"=="0.9.16" set "START_VERSION=0.9"
if defined START_VERSION if not "%START_VERSION%"=="1.0" if not "%START_VERSION%"=="0.9" goto :bad_arguments
if defined START_RENDER if /i not "%START_RENDER%"=="low" if /i not "%START_RENDER%"=="medium" if /i not "%START_RENDER%"=="high" if /i not "%START_RENDER%"=="epic" if /i not "%START_RENDER%"=="cinematic" goto :bad_arguments
if defined START_RENDER set "CARLA_RENDER_PROFILE=%START_RENDER%"
if "%START_CHECK%"=="1" if "%START_REBUILD%"=="1" goto :bad_arguments
if "%START_CHECK%"=="1" if defined START_RESTORE goto :bad_arguments
if "%START_MODE%"=="carla-only" if "%START_REBUILD%"=="1" goto :bad_arguments
if "%START_MODE%"=="carla-only" if defined START_RESTORE goto :bad_arguments
if "%START_SWITCH_REQUESTED%"=="1" if "%START_CHECK%"=="1" goto :bad_arguments
if "%START_SWITCH_REQUESTED%"=="1" if "%START_MODE%"=="carla-only" goto :bad_arguments
if "%START_SWITCH_REQUESTED%"=="1" if not defined START_VERSION goto :bad_arguments
set "START_PYTHON=%START_ROOT%\.venv312\Scripts\python.exe"
if exist "%START_PYTHON%" goto :python_ready
set "START_PYTHON=%START_ROOT%\.venv\Scripts\python.exe"
if exist "%START_PYTHON%" goto :python_ready
if "%START_CHECK%"=="1" goto :missing_python
py.exe -3.12 -m venv "%START_ROOT%\.venv312"
if errorlevel 1 goto :missing_python
set "START_PYTHON=%START_ROOT%\.venv312\Scripts\python.exe"
:python_ready
"%START_PYTHON%" -c "import sys;assert sys.version_info[:2]==(3,12),'Python 3.12 required'"
if errorlevel 1 goto :failure
if "%START_CHECK%"=="1" goto :check
if defined START_VERSION goto :acquire_lock
echo Select CARLA: 1 = 1.0, 2 = 0.9.16. Enter defaults to 1.0.
set "START_CHOICE="
set /p "START_CHOICE=CARLA [1/2]: "
set "START_VERSION=1.0"
if "%START_CHOICE%"=="2" set "START_VERSION=0.9"
if "%START_CHOICE%"=="0.9.16" set "START_VERSION=0.9"
if defined START_CHOICE if not "%START_CHOICE%"=="1" if not "%START_CHOICE%"=="2" if not "%START_CHOICE%"=="1.0" if not "%START_CHOICE%"=="0.9.16" goto :bad_arguments
:acquire_lock
call :ps lock
exit /b %ERRORLEVEL%
:locked
call :ps verify-lock
if errorlevel 1 goto :failure
if not exist "%START_STATE%\logs" mkdir "%START_STATE%\logs"
if errorlevel 1 goto :failure
if "%START_MODE%"=="carla" call :plan_engine_switch
if errorlevel 1 goto :failure
call :carla_configuration
if errorlevel 1 goto :failure
call :renderer_guard
if errorlevel 1 goto :failure
if "%START_MODE%"=="carla-only" goto :carla
"%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;s=Path(os.environ['START_STATE']);e._execution_key(s);e.security.check(s)"
if errorlevel 1 goto :failure
echo [restart] Replacing eight application services; CARLA 2000 and Redis 6379 are preserved.
call :ps snapshot
if errorlevel 1 goto :failure
call :stop_port 5173
if errorlevel 1 goto :failure
call :stop_port 8010
if errorlevel 1 goto :failure
call :stop_port 8000
if errorlevel 1 goto :failure
rem Keep dependencies alive for the old Run's cleanup, seal and durable release.
call :drain_gateway
if errorlevel 1 goto :failure
if "%START_ENGINE_SWITCH%"=="1" call :verify_switch_before_stop
if errorlevel 1 goto :failure
call :stop_port 8001
if errorlevel 1 goto :failure
call :stop_port 18101
if errorlevel 1 goto :failure
call :stop_port 18102
if errorlevel 1 goto :failure
call :stop_port 18107
if errorlevel 1 goto :failure
call :stop_port 18106
if errorlevel 1 goto :failure
call :ps assert-free
if errorlevel 1 goto :failure
if "%START_ENGINE_SWITCH%"=="1" call :switch_engine
if errorlevel 1 goto :failure
call :redis
if errorlevel 1 goto :failure
:carla
"%START_PYTHON%" -c "import os,json;from pathlib import Path;import carla_gateway as g;c=json.loads(Path(os.environ['START_STATE'],'carla-batch.json').read_bytes());g.prepare_client(Path(os.environ['START_PYTHON']),Path(c['selectedRoot']),Path(os.environ['START_STATE']),c['version'],full=os.environ['START_MODE']!='carla-only')"
if errorlevel 1 goto :failure
"%START_PYTHON%" -c "import launcher_runtime as r;raise SystemExit(0 if r.port_owners(2000) else 1)"
if not errorlevel 1 goto :carla_wait
echo [2000] Starting native CARLA engine.
call :ps launch-engine
if errorlevel 1 goto :failure
:carla_wait
set "WAIT_KIND=carla"
set "WAIT_SECONDS=180"
call :wait_ready
if errorlevel 1 goto :failure
if "%START_MODE%"=="carla-only" goto :success
rem All four preparations must complete before any consumer revision is frozen.
call :prepare_role algorithm
if errorlevel 1 goto :failure
call :prepare_role archive
if errorlevel 1 goto :failure
call :prepare_role cloud
if errorlevel 1 goto :failure
call :prepare_role hil
if errorlevel 1 goto :failure
call :start_exam algorithm
if errorlevel 1 goto :failure
call :start_exam archive
if errorlevel 1 goto :failure
call :start_exam cloud
if errorlevel 1 goto :failure
call :start_exam hil
if errorlevel 1 goto :failure
"%CARLA_CLIENT_PYTHON%" -c "import os,json;from pathlib import Path;import carla_gateway as g;c=json.loads(Path(os.environ['START_STATE'],'carla-batch.json').read_bytes());g.write_batch_descriptor(Path(os.environ['START_ROOT']),Path(os.environ['START_PYTHON']),Path(os.environ['START_STATE']),c,exam_mode=os.environ['START_EXAM']=='1')"
if errorlevel 1 goto :failure
set "SERVICE_NAME=gateway"
set "SERVICE_EXE=%CARLA_CLIENT_PYTHON%"
set SERVICE_ARGS=-u "%START_ROOT%\modules\simulation\services\simulation-service\main.py"
set "SERVICE_CWD=%START_ROOT%\modules\simulation\services\simulation-service"
set "SERVICE_DESCRIPTOR=%START_STATE%\batch-launch\gateway.json"
call :launch
if errorlevel 1 goto :failure
set "WAIT_KIND=gateway"
set "WAIT_SECONDS=90"
call :wait_ready
if errorlevel 1 goto :failure
"%START_PYTHON%" -c "import os;from pathlib import Path;import platform_services as p;p.prepare_management(Path(os.environ['START_ROOT']),Path(os.environ['START_PYTHON']));p.write_batch_descriptor(Path(os.environ['START_ROOT']),Path(os.environ['START_PYTHON']),Path(os.environ['START_STATE']))"
if errorlevel 1 goto :failure
set "SERVICE_NAME=management"
set "SERVICE_EXE=%START_PYTHON%"
set "SERVICE_ARGS=-m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --workers 1"
set "SERVICE_CWD=%START_ROOT%\modules\platform\services\platform-api"
set "SERVICE_DESCRIPTOR=%START_STATE%\batch-launch\platform.json"
call :launch
if errorlevel 1 goto :failure
set "WAIT_KIND=platform"
set "WAIT_SECONDS=60"
call :wait_ready
if errorlevel 1 goto :failure
set "START_NODE="
for /f "delims=" %%N in ('where node.exe 2^>nul') do if not defined START_NODE set "START_NODE=%%N"
if not defined START_NODE goto :missing_node
"%START_PYTHON%" -c "import os;from pathlib import Path;import platform_services as p;p.prepare_frontend(Path(os.environ['START_ROOT']),Path(os.environ['START_NODE']))"
if errorlevel 1 goto :failure
set "SERVICE_NAME=workstation"
set "SERVICE_EXE=%START_NODE%"
set SERVICE_ARGS="%START_ROOT%\apps\sim-workstation\node_modules\vite\bin\vite.js" --config vite.platform.config.ts --host 127.0.0.1 --port 5173 --strictPort
set "SERVICE_CWD=%START_ROOT%\apps\sim-workstation"
set "SERVICE_DESCRIPTOR="
call :launch
if errorlevel 1 goto :failure
set "WAIT_KIND=frontend"
set "WAIT_SECONDS=60"
call :wait_ready
if errorlevel 1 goto :failure
"%START_PYTHON%" -c "import os;from pathlib import Path;import scene_editor_service as s;s.prepare(Path(os.environ['START_ROOT']),Path(os.environ['START_PYTHON']),Path(os.environ['START_STATE']),rebuild=os.environ['START_REBUILD']=='1');Path(os.environ['START_STATE'],'editor-python.txt').write_text(s.scene_editor_spec(Path(os.environ['START_ROOT']))[0][0],encoding='utf8')"
if errorlevel 1 goto :failure
set "SERVICE_NAME=scene-editor"
set /p "SERVICE_EXE=" < "%START_STATE%\editor-python.txt"
set "SERVICE_ARGS=-I -B -m uvicorn app.site:app --app-dir . --host 127.0.0.1 --port 8010 --workers 1"
set "SERVICE_CWD=%START_ROOT%\modules\scene-editor\services\scene-editor-service\api"
set "SERVICE_DESCRIPTOR="
call :launch
if errorlevel 1 goto :failure
set "WAIT_KIND=editor"
set "WAIT_SECONDS=60"
call :wait_ready
if errorlevel 1 goto :failure
set "WAIT_KIND=routes"
set "WAIT_SECONDS=25"
call :wait_ready
if errorlevel 1 goto :failure
if "%START_EXAM%"=="0" call :restore_ego
if errorlevel 1 goto :failure
if "%START_EXAM%"=="0" call :verify_sensors
if errorlevel 1 goto :failure
set "START_URL=http://127.0.0.1:5173/ai-exam"
if "%START_EXAM%"=="0" set "START_URL=http://127.0.0.1:5173/"
echo Ready: %START_URL%
echo Scene editor: http://127.0.0.1:8010/compose
if "%START_BROWSER%"=="1" start "" "%START_URL%"
:success
if "%START_CHECK%"=="0" "%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;s=Path(os.environ['START_STATE']);e._write(s/'carla-version.json',dict(version=os.environ['CARLA_FAMILY']))"
if errorlevel 1 goto :failure
echo [ready] Startup complete. productionAccepted=false
exit /b 0
:plan_engine_switch
"%START_PYTHON%" -c "import os;from pathlib import Path;import carla_version_switch as v,exam_services as e;s=Path(os.environ['START_STATE']);p=v.prepare_batch_switch(os.environ['START_VERSION'],s,Path(os.environ['START_ROOT']));e._write(s/'carla-switch-plan.json',p);(s/'carla-switch-required.txt').write_text('1' if p['requiresSwitch'] else '0',encoding='ascii');(s/'carla-carry-ego.txt').write_text(p.get('restoreBlueprint') or '',encoding='ascii')"
if errorlevel 1 exit /b 1
set /p "START_ENGINE_SWITCH=" < "%START_STATE%\carla-switch-required.txt"
set /p "START_CARRY_EGO=" < "%START_STATE%\carla-carry-ego.txt"
exit /b 0
:verify_switch_before_stop
"%START_PYTHON%" -c "import os,json;from pathlib import Path;import carla_version_switch as v;s=Path(os.environ['START_STATE']);v.verify_batch_switch(json.loads((s/'carla-switch-plan.json').read_bytes()),'before-stop',s,Path(os.environ['START_ROOT']))"
exit /b %ERRORLEVEL%
:switch_engine
"%START_PYTHON%" -c "import os,json;from pathlib import Path;import carla_version_switch as v;s=Path(os.environ['START_STATE']);v.verify_batch_switch(json.loads((s/'carla-switch-plan.json').read_bytes()),'after-gateway-stop',s,Path(os.environ['START_ROOT']))"
if errorlevel 1 exit /b 1
call :ps stop-engine
if errorlevel 1 exit /b 1
set "START_ENGINE_SWITCH=0"
call :carla_configuration
exit /b %ERRORLEVEL%
:carla_configuration
if "%START_CHECK%"=="1" goto :carla_check_configuration
"%START_PYTHON%" -c "import os,json;from pathlib import Path;import carla_gateway as g;s=Path(os.environ['START_STATE']);s.mkdir(parents=True,exist_ok=True);c=g.batch_configuration(Path(os.environ['START_ROOT']),s,None if os.environ['START_ENGINE_SWITCH']=='1' else os.environ.get('START_VERSION') or None);(s/'carla-batch.json').write_text(json.dumps(c),encoding='utf8');(s/'carla-client-python.txt').write_text(c['clientPython'],encoding='utf8');(s/'carla-family.txt').write_text(c['version'],encoding='ascii');print('[carla] CARLA '+c['displayVersion']+' : '+c['selectedRoot'])"
if errorlevel 1 exit /b 1
set /p "CARLA_CLIENT_PYTHON=" < "%START_STATE%\carla-client-python.txt"
set /p "CARLA_FAMILY=" < "%START_STATE%\carla-family.txt"
set "CARLA_VERSION=%CARLA_FAMILY%"
exit /b 0
:carla_check_configuration
set "CARLA_CLIENT_PYTHON="
set "CARLA_FAMILY="
for /f "tokens=1,* delims==" %%A in ('call "%START_PYTHON%" -c "import os;from pathlib import Path;import carla_gateway as g;c=g.batch_configuration(Path(os.environ['START_ROOT']),Path(os.environ['START_STATE']),os.environ.get('START_VERSION') or None);print('CARLA_CLIENT_PYTHON='+c['clientPython']);print('CARLA_FAMILY='+c['version'])"') do if "%%A"=="CARLA_CLIENT_PYTHON" set "CARLA_CLIENT_PYTHON=%%B"
for /f "tokens=1,* delims==" %%A in ('call "%START_PYTHON%" -c "import os;from pathlib import Path;import carla_gateway as g;c=g.batch_configuration(Path(os.environ['START_ROOT']),Path(os.environ['START_STATE']),os.environ.get('START_VERSION') or None);print('CARLA_FAMILY='+c['version'])"') do if "%%A"=="CARLA_FAMILY" set "CARLA_FAMILY=%%B"
if not defined CARLA_CLIENT_PYTHON exit /b 1
if not defined CARLA_FAMILY exit /b 1
if not "%CARLA_FAMILY%"=="1.0" if not "%CARLA_FAMILY%"=="0.9" exit /b 1
set "CARLA_VERSION=%CARLA_FAMILY%"
exit /b 0
:redis
set "WAIT_KIND=redis"
call :probe
if not errorlevel 1 exit /b 0
"%START_PYTHON%" -c "import auth_redis as a;assert a.configured_url()==a.DEFAULT_URL,'Configured Redis unavailable; restore that service first'"
if errorlevel 1 exit /b 1
docker.exe compose -f "%START_ROOT%\deploy\docker-compose.yml" up -d auth-redis
if errorlevel 1 exit /b 1
set "WAIT_SECONDS=45"
call :wait_ready
exit /b %ERRORLEVEL%
:prepare_role
set "EXAM_ROLE=%~1"
echo [exam] Preparing %~1 dependencies and configuration.
"%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;e.prepare_role(Path(os.environ['START_ROOT']),Path(os.environ['START_PYTHON']),Path(os.environ['START_STATE']),os.environ['EXAM_ROLE'])"
exit /b %ERRORLEVEL%
:start_exam
set "EXAM_ROLE=%~1"
"%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;e.write_launch_descriptor(os.environ['EXAM_ROLE'],Path(os.environ['START_STATE']))"
if errorlevel 1 exit /b 1
set "SERVICE_NAME=%~1"
set "SERVICE_EXE=%START_STATE%\exam-services\venvs\%~1\Scripts\python.exe"
set "SERVICE_DESCRIPTOR=%START_STATE%\exam-services\batch-launch\%~1.json"
if "%~1"=="algorithm" set "SERVICE_CWD=%START_ROOT%\modules\algorithm_center\services\algorithm-service"
if "%~1"=="archive" set "SERVICE_CWD=%START_ROOT%\modules\data_storage\services\archive-service"
if "%~1"=="cloud" set "SERVICE_CWD=%START_ROOT%\modules\cloud_control\services\cloud-control-service"
if "%~1"=="hil" set "SERVICE_CWD=%START_ROOT%\modules\hil_gateway\services\hil-gateway"
set SERVICE_ARGS=-u "%SERVICE_CWD%\main.py"
if "%~1"=="cloud" set "SERVICE_ARGS=-m aw_cloud_control.cluster_api"
call :launch
if errorlevel 1 exit /b 1
set "WAIT_KIND=exam"
set "WAIT_SECONDS=90"
call :wait_ready
exit /b %ERRORLEVEL%
:launch
echo [start] %SERVICE_NAME%
call :ps launch
exit /b %ERRORLEVEL%
:stop_port
set "STOP_PORT=%~1"
call :ps stop-port
exit /b %ERRORLEVEL%
:drain_gateway
set "DRAIN_STATUS=forced-unconfirmed"
set "DRAIN_RUN="
"%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;s=Path(os.environ['START_STATE']);e._write(s/'last-gateway-drain.json',e.restart_probe(s))"
if errorlevel 1 exit /b 1
call :read_drain
if "%DRAIN_STATUS%"=="idle" goto :reserve_restart
if "%DRAIN_STATUS%"=="not-running" exit /b 0
if not "%DRAIN_STATUS%"=="active" goto :drain_unconfirmed
if not defined DRAIN_RUN goto :drain_unconfirmed
"%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;s=Path(os.environ['START_STATE']);e._write(s/'last-gateway-drain.json',e.restart_stop(s,os.environ['DRAIN_RUN']))"
if errorlevel 1 exit /b 1
call :read_drain
if not "%DRAIN_STATUS%"=="stop-requested" goto :drain_unconfirmed
set "WAIT_SECONDS=30"
call :wait_begin
:drain_poll
"%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;s=Path(os.environ['START_STATE']);e._write(s/'last-gateway-drain.json',e.restart_release(s,os.environ['DRAIN_RUN']))"
if errorlevel 1 exit /b 1
call :read_drain
if "%DRAIN_STATUS%"=="exam-released" goto :reserve_restart
if not "%DRAIN_STATUS%"=="pending" goto :drain_unconfirmed
call :ps wait
if not errorlevel 1 goto :drain_poll
"%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;s=Path(os.environ['START_STATE']);e._write(s/'last-gateway-drain.json',dict(status='forced-unconfirmed',reason='cleanup-deadline',runId=os.environ['DRAIN_RUN'],cleanupClaimed=False,requiresReconciliation=True,productionAccepted=False))"
goto :drain_unconfirmed
:reserve_restart
"%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;s=Path(os.environ['START_STATE']);p=s/'last-gateway-drain.json';v=e._json(p);r=e.restart_reserve(s);v.update(reservation=r);v.update(r if r['status']=='forced-unconfirmed' else {});e._write(p,v)"
if errorlevel 1 exit /b 1
if "%START_ENGINE_SWITCH%"=="1" "%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;s=Path(os.environ['START_STATE']);p=s/'carla-switch-plan.json';v=e._json(p);v['reservationOwner']=e._json(s/'last-gateway-drain.json').get('reservation',{}).get('ownerId');e._write(p,v)"
if errorlevel 1 exit /b 1
call :read_drain
if "%DRAIN_STATUS%"=="forced-unconfirmed" goto :drain_unconfirmed
echo [restart] Gateway idle or Run release confirmed.
exit /b 0
:drain_unconfirmed
echo [restart] forced-unconfirmed: restarting services; native actors and durable Run reservations retained.
exit /b 0
:read_drain
for /f "tokens=1,* delims==" %%A in ('call "%START_PYTHON%" -c "import os,json;from pathlib import Path;v=json.loads(Path(os.environ['START_STATE'],'last-gateway-drain.json').read_bytes());print('DRAIN_STATUS='+v['status']);print('DRAIN_RUN='+(v.get('runId') or ''))"') do set "%%A=%%B"
exit /b 0
:wait_begin
for /f "delims=" %%T in ('powershell.exe -NoProfile -Command "[Diagnostics.Stopwatch]::GetTimestamp()+[long]$env:WAIT_SECONDS*[Diagnostics.Stopwatch]::Frequency"') do set "WAIT_END=%%T"
exit /b 0
:wait_ready
call :wait_begin
:wait_loop
call :probe > "%START_STATE%\last-probe.log" 2>&1
if not errorlevel 1 (echo [ready] %WAIT_KIND%& exit /b 0)
call :ps wait
if not errorlevel 1 goto :wait_loop
echo [ERROR] %WAIT_KIND% readiness timed out. Last probe:
type "%START_STATE%\last-probe.log"
exit /b 1
:probe
if "%WAIT_KIND%"=="redis" "%START_PYTHON%" -c "import auth_redis as a;assert a.ready(a.configured_url()),'Redis PING failed'"
if "%WAIT_KIND%"=="redis" exit /b %ERRORLEVEL%
if "%WAIT_KIND%"=="carla" goto :probe_carla
if "%WAIT_KIND%"=="exam" "%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;e.record_started(os.environ['EXAM_ROLE'],Path(os.environ['START_STATE']))"
if "%WAIT_KIND%"=="exam" exit /b %ERRORLEVEL%
if "%WAIT_KIND%"=="platform" "%START_PYTHON%" -c "import os;from pathlib import Path;import platform_services as p,exam_services as e,launcher_runtime as r;assert p.management_ready();assert r.get_json(p.MANAGEMENT+'/health')['examConfigurationRevision']==e.consumer_environment('platform',Path(os.environ['START_STATE']))['AW_HIL_LOCAL_EXAM_REVISION']"
if "%WAIT_KIND%"=="platform" exit /b %ERRORLEVEL%
if "%WAIT_KIND%"=="frontend" "%START_PYTHON%" -c "import platform_services as p;assert p.frontend_ready(),'Frontend/auth proxy not ready'"
if "%WAIT_KIND%"=="frontend" exit /b %ERRORLEVEL%
if "%WAIT_KIND%"=="editor" "%START_PYTHON%" -c "import os;from pathlib import Path;import scene_editor_service as s;assert s.ready(root=Path(os.environ['START_ROOT'])),'Editor static/API not ready'"
if "%WAIT_KIND%"=="editor" exit /b %ERRORLEVEL%
if "%WAIT_KIND%"=="routes" "%START_PYTHON%" -c "import platform_services as p;v=p.startup_route_problem('carla');assert v is None,v"
if "%WAIT_KIND%"=="routes" exit /b %ERRORLEVEL%
if "%WAIT_KIND%"=="gateway" goto :probe_gateway
if "%WAIT_KIND%"=="sensors" goto :probe_sensors
exit /b 1
:renderer_guard
"%START_PYTHON%" -c "import os;from pathlib import Path;import carla_gateway as g,renderer_readiness as r;c=g.batch_configuration(Path(os.environ['START_ROOT']),Path(os.environ['START_STATE']),os.environ['CARLA_FAMILY']);v=r.verify_renderer(c['selectedRoot'],c['version']);print('[carla-render] '+v['status']+'; rendered frames not verified')"
exit /b %ERRORLEVEL%
:probe_carla
call :renderer_guard
if errorlevel 1 exit /b 1
"%START_PYTHON%" -c "import os;from pathlib import Path;import carla_gateway as g;g.probe_native(Path(os.environ['START_STATE']),os.environ['CARLA_FAMILY'],persist=os.environ['START_CHECK']!='1')"
exit /b %ERRORLEVEL%
:probe_gateway
if "%START_CHECK%"=="1" goto :probe_gateway_check
"%START_PYTHON%" -c "import os,json;from pathlib import Path;import exam_services as e,launcher_runtime as r,carla_gateway as g;s=Path(os.environ['START_STATE']);n=json.loads((s/'carla-native-probe.json').read_bytes());k=e._execution_key(s);exam=os.environ['START_EXAM']=='1';v=r.get_json('http://127.0.0.1:8001'+('/api/engine/exam/readiness' if exam else '/api/engine/session'),timeout=15,headers={'X-AIStar-Execution-Key':k});assert (v.get('contractVersion')=='aw-hil.exam-readiness/1' and v.get('ready') is True and v.get('worldId')==n['worldId'] and v.get('configurationRevision')==e.consumer_environment('gateway',s)['AW_HIL_LOCAL_EXAM_REVISION']) if exam else (g.gateway_is_ours(v) and g.gateway_ready(v) and v['source']['worldId']==n['worldId']);e._write(s/'gateway-ready.json',v)"
exit /b %ERRORLEVEL%
:probe_gateway_check
"%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e,launcher_runtime as r,carla_gateway as g;s=Path(os.environ['START_STATE']);n=g.probe_native(s,os.environ['CARLA_FAMILY'],persist=False);k=e._execution_key(s);exam=os.environ['START_EXAM']=='1';v=r.get_json('http://127.0.0.1:8001'+('/api/engine/exam/readiness' if exam else '/api/engine/session'),timeout=15,headers={'X-AIStar-Execution-Key':k});assert (v.get('contractVersion')=='aw-hil.exam-readiness/1' and v.get('ready') is True and v.get('worldId')==n['worldId'] and v.get('configurationRevision')==e.consumer_environment('gateway',s)['AW_HIL_LOCAL_EXAM_REVISION']) if exam else (g.gateway_is_ours(v) and g.gateway_ready(v) and v['source']['worldId']==n['worldId'])"
exit /b %ERRORLEVEL%
:restore_ego
"%CARLA_CLIENT_PYTHON%" -c "import os;from pathlib import Path;import launcher_runtime as r,exam_services as e;from ego_restore import reconcile_ego,restore_ego;from infrastructure.carla.ego_preference import preferred_blueprint,remember_blueprint;s=Path(os.environ['START_STATE']);v=r.get_json('http://127.0.0.1:8001/api/engine/session');m=os.environ.get('START_RESTORE');b={'model3':'vehicle.tesla.model3','patrol':'vehicle.nissan.patrol'}.get(m);v,expected=reconcile_ego(v,s,requested_blueprint=b if not v['connected'] else None);b=os.environ.get('START_CARRY_EGO') or b or preferred_blueprint(s);assert m!='last' or b or v['connected'],'No verified ego history';v,expected=restore_ego(v,e._execution_key(s),b,s) if not v['connected'] and m!='spectator' and b else (v,expected);remember_blueprint(s,b) if b and v['connected'] else None;e._write(s/'ego-sensor-check.json',dict(session=v,expected=expected,previous=None))"
exit /b %ERRORLEVEL%
:verify_sensors
"%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;assert e._json(Path(os.environ['START_STATE'])/'ego-sensor-check.json')['session']['connected'] is True"
if errorlevel 1 exit /b 0
set "WAIT_KIND=sensors"
set "WAIT_SECONDS=15"
call :wait_ready
exit /b %ERRORLEVEL%
:probe_sensors
"%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e,launcher_runtime as r;from ego_readiness import check_sensors;p=Path(os.environ['START_STATE'])/'ego-sensor-check.json';v=e._json(p);session=r.get_json('http://127.0.0.1:8001/api/engine/session');status=r.get_json('http://127.0.0.1:8001/api/status');assert session.get('gatewayId')==v['session']['gatewayId'] and session.get('source')==v['session']['source'],'Sensor source changed';report,issue=check_sensors(session,status,v['previous'],expected=v['expected']);first=v['previous'] is None;v['previous']=report or v['previous'];e._write(p,v);assert report is not None and not first,issue or 'Waiting for second advancing native sensor sample'"
exit /b %ERRORLEVEL%
:check
call :carla_configuration
if errorlevel 1 goto :failure
set "WAIT_KIND=carla"
call :probe
if errorlevel 1 goto :failure
if "%START_MODE%"=="carla-only" goto :success
set "WAIT_KIND=redis"
call :probe
if errorlevel 1 goto :failure
"%START_PYTHON%" -c "import os;from pathlib import Path;import exam_services as e;v=e.check(Path(os.environ['START_STATE']));print(v);assert v['ready'] is True"
if errorlevel 1 goto :failure
set "WAIT_KIND=gateway"
call :probe
if errorlevel 1 goto :failure
set "WAIT_KIND=platform"
call :probe
if errorlevel 1 goto :failure
set "WAIT_KIND=frontend"
call :probe
if errorlevel 1 goto :failure
set "WAIT_KIND=editor"
call :probe
if errorlevel 1 goto :failure
set "WAIT_KIND=routes"
call :probe
if errorlevel 1 goto :failure
goto :success
:ps
set "START_PS_BLOCK=%~1"
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop';try{$t=[IO.File]::ReadAllText($env:START_ENTRY,[Text.Encoding]::UTF8);$n=[regex]::Escape($env:START_PS_BLOCK);$m=[regex]::Match($t,'(?ms)^#<'+$n+'>\r?\n(.*?)^#</'+$n+'>');if(-not $m.Success){throw 'Missing BAT OS primitive'};& ([scriptblock]::Create($m.Groups[1].Value))}catch{Write-Host ('[ERROR] '+$_.Exception.Message);exit 1}"
exit /b %ERRORLEVEL%
:missing_python
echo [ERROR] Python 3.12 required. Install it with the py launcher.
exit /b 1
:missing_node
echo [ERROR] Node.js was not found.
goto :failure
:bad_arguments
echo [ERROR] Invalid startup arguments. Use start_all.bat --help.
exit /b 2
:failure
echo [ERROR] Startup failed. Service logs: %START_STATE%\logs
exit /b 1
:help
echo Usage: start_all.bat [carla^|carla-only] [--check] [--no-browser]
echo   --carla-version 1.0^|0.9.16   Select the installed CARLA/SDK pair.
echo   --workstation                 Open / with ego restoration.
echo   --restore-ego [last^|model3^|patrol]   Explicit restoration policy.
echo   --spectator                   Retain actors without automatic restoration.
echo   --render low^|medium^|high^|epic^|cinematic
echo   --rebuild-scene-editor        Rebuild the editor if requested.
echo   --switch-version             Explicit switch; requires a selected version and verified idle ownership.
echo Normal startup restarts eight application services and preserves CARLA and Redis.
echo --check and --help do not start/stop services. carla-only only checks/starts CARLA.
exit /b 0

#<lock>
[IO.Directory]::CreateDirectory($env:START_STATE) | Out-Null
$f=[IO.File]::Open((Join-Path $env:START_STATE 'start-all.lock'),'OpenOrCreate','ReadWrite','ReadWrite')
try {try {$f.Lock(0,1)} catch {throw 'Another startup is in progress'}
    $env:START_LOCK_PID=[string]$PID
    $env:START_LOCK_CREATED=[string](Get-Process -Id $PID).StartTime.ToUniversalTime().Ticks
    & $env:START_ENTRY --locked
    $code=$LASTEXITCODE
    exit $code
} finally {$f.Dispose()}
#</lock>
#<verify-lock>
$p=Get-Process -Id ([int]$env:START_LOCK_PID) -ErrorAction Stop
if($p.StartTime.ToUniversalTime().Ticks -ne [long]$env:START_LOCK_CREATED){throw 'Startup lock owner changed'}
#</verify-lock>
#<snapshot>
$ports=@(5173,8010,8000,8001,18101,18102,18107,18106)
$listeners=@(Get-NetTCPConnection -State Listen -ErrorAction Stop)
$protected=@($listeners | Where-Object {$_.LocalPort -in @(2000,6379)} | Select-Object -ExpandProperty OwningProcess -Unique)+@($PID,[int]$env:START_LOCK_PID)
$rows=@()
foreach($port in $ports){
    foreach($id in @($listeners | Where-Object LocalPort -eq $port | Select-Object -ExpandProperty OwningProcess -Unique)){
        if($id -le 0 -or $protected -contains $id){throw 'Application listener shares a protected process'}
        $p=Get-Process -Id $id -ErrorAction Stop
        try{$handle=$p.Handle;$rows+=@{port=$port;pid=$id;created=[string]$p.StartTime.ToUniversalTime().Ticks}}finally{$p.Dispose()}
    }
}
$report=@{policy='restart-local-services-every-start';root=$env:START_ROOT;status='captured';at=[DateTime]::UtcNow.ToString('o');captured=$rows;services=@();preservedPorts=@(2000,6379);productionAccepted=$false}
[IO.File]::WriteAllText((Join-Path $env:START_STATE 'last-service-restart.json'),($report | ConvertTo-Json -Depth 12),(New-Object Text.UTF8Encoding($false)))
#</snapshot>
#<stop-port>
$port=[int]$env:STOP_PORT
if($port -notin @(5173,8010,8000,8001,18101,18102,18107,18106)){throw 'Unauthorized stop port'}
$path=Join-Path $env:START_STATE 'last-service-restart.json'
$report=[IO.File]::ReadAllText($path) | ConvertFrom-Json
$rows=@($report.captured | Where-Object port -eq $port)
$original=@($rows | ForEach-Object {[int]$_.pid})
$receipt=@{port=$port;stopped=@();exited=@();released=$false}
foreach($row in $rows){
    $listeners=@(Get-NetTCPConnection -State Listen -ErrorAction Stop)
    $current=@($listeners | Where-Object LocalPort -eq $port | Select-Object -ExpandProperty OwningProcess -Unique)
    if(@($current | Where-Object {$original -notcontains $_}).Count){throw 'Port has a new listener; successor retained'}
    $p=Get-Process -Id ([int]$row.pid) -ErrorAction SilentlyContinue
    if($null -eq $p){$receipt.exited+=@([int]$row.pid);continue}
    try {
        $handle=$p.Handle
        if($p.StartTime.ToUniversalTime().Ticks -ne [long]$row.created){throw 'PID creation changed; successor retained'}
        if($p.HasExited){$receipt.exited+=@([int]$row.pid);continue}
        if($current -notcontains [int]$row.pid){throw 'Listener identity changed; retained'}
        $protected=@($listeners | Where-Object {$_.LocalPort -in @(2000,6379)} | Select-Object -ExpandProperty OwningProcess -Unique)+@($PID,[int]$env:START_LOCK_PID)
        if($protected -contains [int]$row.pid){throw 'Process owns a protected port; retained'}
        $latest=@(Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object LocalPort -eq $port | Select-Object -ExpandProperty OwningProcess -Unique)
        if(@($latest | Where-Object {$original -notcontains $_}).Count -or $latest -notcontains [int]$row.pid){throw 'Listener changed before termination; retained'}
        Stop-Process -InputObject $p -Force -ErrorAction Stop
        if(-not $p.WaitForExit(15000)){throw 'Process exit not confirmed'}
        $receipt.stopped+=@([int]$row.pid)
        Write-Host ('[restart] Stopped port '+$port+' PID '+$row.pid)
    } finally {$p.Dispose()}
}
$remaining=@(Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object LocalPort -eq $port)
if($remaining.Count){throw 'Port rebound or not released; new listener retained'}
$receipt.released=$true
$report.services+=@($receipt)
$report.status='stopping'
if(@($report.services).Count -eq 8){$report.status='service-ports-released'}
[IO.File]::WriteAllText($path,($report | ConvertTo-Json -Depth 12),(New-Object Text.UTF8Encoding($false)))
#</stop-port>
#<stop-engine>
$plan=[IO.File]::ReadAllText((Join-Path $env:START_STATE 'carla-switch-plan.json')) | ConvertFrom-Json
if($env:START_ENGINE_SWITCH -ne '1' -or $plan.requiresSwitch -ne $true){throw 'No explicit verified engine switch'}
$drain=[IO.File]::ReadAllText((Join-Path $env:START_STATE 'last-gateway-drain.json')) | ConvertFrom-Json
if($plan.reservationOwner -notmatch '^version-switch/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' -or $drain.status -notin @('idle','exam-released') -or $drain.reservation.status -ne 'reserved' -or $drain.reservation.ownerId -ne $plan.reservationOwner){throw 'Engine switch has no confirmed matching idle reservation'}
$id=[int]$plan.engine.pid
$p=Get-Process -Id $id -ErrorAction Stop
try{
    $handle=$p.Handle
    if($p.StartTime.ToUniversalTime().ToFileTimeUtc() -ne [long]$plan.engine.created){throw 'Engine PID identity changed; retained'}
    $rows=@(Get-NetTCPConnection -State Listen -ErrorAction Stop)
    $owners=@($rows | Where-Object LocalPort -eq 2000 | Select-Object -ExpandProperty OwningProcess -Unique)
    if($owners.Count -ne 1 -or $owners[0] -ne $id -or @($rows | Where-Object {$_.LocalPort -eq 8001}).Count -or @($rows | Where-Object {$_.LocalPort -eq 6379 -and $_.OwningProcess -eq $id}).Count){throw 'Engine listener or ownership changed; retained'}
    Stop-Process -InputObject $p -Force -ErrorAction Stop
    if(-not $p.WaitForExit(15000)){throw 'Engine exit not confirmed'}
}finally{$p.Dispose()}
if(@(Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object LocalPort -eq 2000).Count){throw 'CARLA port rebound; successor retained'}
Write-Host '[carla] Explicit idle version switch: previous engine exited.'
#</stop-engine>
#<assert-free>
$rows=@(Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object {$_.LocalPort -in @(5173,8010,8000,8001,18101,18102,18107,18106)})
if($rows.Count){throw 'Application port rebound after cleanup; successor retained'}
#</assert-free>
#<launch>
$q=[string][char]34
$psi=New-Object Diagnostics.ProcessStartInfo
$psi.FileName=$env:ComSpec
$log=Join-Path $env:START_STATE ('logs\'+$env:SERVICE_NAME+'.log')
$psi.Arguments='/d /s /c '+$q+$q+$env:SERVICE_EXE+$q+' '+$env:SERVICE_ARGS+' 1>>'+$q+$log+$q+' 2>&1'+$q
$psi.WorkingDirectory=$env:SERVICE_CWD
$psi.UseShellExecute=$false
$psi.CreateNoWindow=$true
$psi.RedirectStandardInput=$true
$psi.RedirectStandardOutput=$true
$psi.RedirectStandardError=$true
foreach($key in @($psi.EnvironmentVariables.Keys)){
    if($key -like 'AW_HIL_*' -or $key -like 'AW_CLOUD_*' -or $key -like 'START_*' -or $key -like 'SERVICE_*' -or $key -in @('PYTHONPATH','PYTHONHOME','AISTAR_SERVICE_RESTART_ID','AISTAR_SERVICE_RESTART_PARENT')){$psi.EnvironmentVariables.Remove($key)}
}
if($env:SERVICE_DESCRIPTOR){
    $d=[IO.File]::ReadAllText($env:SERVICE_DESCRIPTOR) | ConvertFrom-Json
    foreach($item in $d.environment.PSObject.Properties){$psi.EnvironmentVariables[$item.Name]=[string]$item.Value}
    foreach($item in $d.secretEnvironmentFiles.PSObject.Properties){$psi.EnvironmentVariables[$item.Name]=[IO.File]::ReadAllText([string]$item.Value).TrimEnd([char]13,[char]10)}
}
if($env:SERVICE_NAME -eq 'workstation'){$psi.EnvironmentVariables['VITE_BACKEND_URL']='http://127.0.0.1:8000'}
if($env:SERVICE_NAME -eq 'scene-editor'){
    $psi.EnvironmentVariables['PLATFORM_API_URL']='http://127.0.0.1:8000'
    $psi.EnvironmentVariables['SCENE_EDITOR_STATIC_DIR']=Join-Path $env:START_ROOT 'modules\scene-editor\services\scene-editor-service\web\dist'
}
$p=[Diagnostics.Process]::Start($psi)
if($null -eq $p){throw 'Process creation failed'}
$p.StandardInput.Close()
$p.StandardOutput.Close()
$p.StandardError.Close()
$p.Dispose()
#</launch>
#<launch-engine>
$d=[IO.File]::ReadAllText((Join-Path $env:START_STATE 'carla-batch.json')) | ConvertFrom-Json
Start-Process -FilePath $d.engineExe -ArgumentList $d.engineArguments -WorkingDirectory $d.engineCwd -WindowStyle Hidden -ErrorAction Stop | Out-Null
#</launch-engine>
#<wait>
if([Diagnostics.Stopwatch]::GetTimestamp() -ge [long]$env:WAIT_END){exit 1}
Start-Sleep -Milliseconds 250
#</wait>
