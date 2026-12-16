@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Default: start CARLA, the execution gateway, the management API and the workstation.
rem Modes: carla (default), carla-only. Options: --check, --no-browser,
rem Auto-restore last verified ego only in an idle empty world. --spectator skips restoration.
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
