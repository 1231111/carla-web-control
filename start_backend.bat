@echo off
setlocal
set "CARLA_ROOT=D:\CARLA\CARLA_0.9.16"
set "CARLA_TM_PORT=8100"
set "PY=C:\Users\abc\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
cd /d "%~dp0backend"
"%PY%" -m pip install -r requirements.txt
"%PY%" -m pip install "D:\CARLA\CARLA_0.9.16\PythonAPI\carla\dist\carla-0.9.16-cp312-cp312-win_amd64.whl"
"%PY%" -m uvicorn main:app --host 127.0.0.1 --port 8001
