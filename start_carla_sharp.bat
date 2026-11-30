@echo off
setlocal
set "CARLA_ROOT=D:\CARLA\CARLA_0.9.16"
cd /d "%CARLA_ROOT%"
start "CARLA 0.9.16 Sharp" "%CARLA_ROOT%\CarlaUE4.exe" -quality-level=Epic -carla-rpc-port=2000 -windowed -ResX=2560 -ResY=1600
