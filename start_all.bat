@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Default: start the complete local AI exam stack and open /ai-exam, without spawning world actors.
rem Includes Redis, CARLA, gateway, platform, frontend, scene editor, algorithm, archive, cloud and HIL APIs.
rem Use --workstation for the live-camera workstation and its existing vehicle restoration policy.
rem The editor frontend builds when missing or changed; --rebuild-scene-editor forces a rebuild.
rem CARLA version: interactive choice 1=1.0 / 2=0.9.16 (Enter defaults to 1.0);
rem skip the prompt with --carla-version 1.0|0.9.16 or env CARLA_VERSION=1.0|0.9.16.
rem Modes: carla (default), carla-only. Options: --check, --no-browser,
rem Default exam mode retains existing actors and leaves a clean world empty until explicit Run start.
rem In --workstation mode, auto-restore the last verified ego only in an idle empty world.
rem --spectator skips restoration; --restore-ego selects the traditional workstation mode.
rem --restore-ego last|model3|patrol requests a specific restore policy.
rem --render low|medium|high|epic|cinematic (engine render quality, see README).
set "ENTRY=%~dp0deploy\windows\start_all.py"
if exist "%~dp0.venv312\Scripts\python.exe" goto :venv312
if exist "%~dp0.venv\Scripts\python.exe" goto :venv
where py.exe >nul 2>nul
if errorlevel 1 goto :system
py.exe -3.12 "%ENTRY%" %*
goto :done
:system
python.exe "%ENTRY%" %*
goto :done
:venv312
"%~dp0.venv312\Scripts\python.exe" "%ENTRY%" %*
goto :done
:venv
"%~dp0.venv\Scripts\python.exe" "%ENTRY%" %*
:done
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" if "%~1"=="" (
    echo Press any key to close . . .
    pause >nul
)
exit /b %RESULT%
