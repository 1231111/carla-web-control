@echo off
setlocal
set "CARLA_ROOT=D:\CARLA\CARLA_0.9.16"
set "CARLA_TM_PORT=8100"
set "AISTAR_AUTO_START_CARLA=1"
set "AISTAR_AUTO_CONNECT_CARLA=1"
cd /d "%~dp0backend"
"%~dp0.venv312\Scripts\python.exe" main.py
