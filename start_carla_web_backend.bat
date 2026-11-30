@echo off
setlocal
set "CARLA_ROOT=D:\CARLA\CARLA_0.9.16"
cd /d "%CARLA_ROOT%"
start "CARLA Web Backend" "%CARLA_ROOT%\CarlaUE4.exe" -quality-level=Low -carla-rpc-port=2000 -RenderOffScreen -nosound -benchmark -fps=20 -ResX=1280 -ResY=720
