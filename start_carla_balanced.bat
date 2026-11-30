@echo off
setlocal
set "CARLA_ROOT=D:\CARLA\CARLA_0.9.16"
cd /d "%CARLA_ROOT%"
start "CARLA 0.9.16 Balanced" "%CARLA_ROOT%\CarlaUE4.exe" -quality-level=Epic -carla-rpc-port=2000 -windowed -ResX=1920 -ResY=1200
