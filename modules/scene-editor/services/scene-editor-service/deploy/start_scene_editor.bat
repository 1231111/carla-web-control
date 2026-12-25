@echo off
setlocal
set "release=%~dp0.."
if not "%~1"=="" set "release=%~f1"
cd /d "%release%\api" || exit /b 1
if not defined SCENE_EDITOR_PORT set "SCENE_EDITOR_PORT=8010"
if not defined SCENE_EDITOR_MODELING_HOME if exist "..\.source-checkout" if exist "..\..\..\.modeling\" set "SCENE_EDITOR_MODELING_HOME=%CD%\..\..\..\.modeling"
if not defined SCENE_EDITOR_MODELING_HOME if exist "..\.modeling\" set "SCENE_EDITOR_MODELING_HOME=%CD%\..\.modeling"
if not defined SCENE_EDITOR_MODELING_HOME set "SCENE_EDITOR_MODELING_HOME=%LOCALAPPDATA%\aw-hil\scene-editor\modeling"
if not exist "%SCENE_EDITOR_MODELING_HOME%" (
  mkdir "%SCENE_EDITOR_MODELING_HOME%" || exit /b 1
)
set "SCENE_EDITOR_STATIC_DIR=%CD%\..\web\dist"
set "scene_python=..\.venv\Scripts\python.exe"
if not exist "%scene_python%" if exist "..\.source-checkout" if exist "..\..\..\.venv\Scripts\python.exe" set "scene_python=..\..\..\.venv\Scripts\python.exe"
"%scene_python%" -I -B -m uvicorn app.site:app --app-dir . --host 127.0.0.1 --port "%SCENE_EDITOR_PORT%" --workers 1
exit /b %errorlevel%
