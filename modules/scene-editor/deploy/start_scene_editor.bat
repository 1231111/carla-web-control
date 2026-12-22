@echo off
setlocal
set "release=%~dp0.."
if not "%~1"=="" set "release=%~f1"
cd /d "%release%\api" || exit /b 1
if not defined SCENE_EDITOR_PORT set "SCENE_EDITOR_PORT=8010"
set "SCENE_EDITOR_STATIC_DIR=%CD%\..\web\dist"
"..\.venv\Scripts\python.exe" -I -B -m uvicorn app.site:app --app-dir . --host 127.0.0.1 --port "%SCENE_EDITOR_PORT%" --workers 1
exit /b %errorlevel%
