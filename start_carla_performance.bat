@echo off
setlocal
set "CARLA_ROOT=D:\CARLA\CARLA_0.9.16"
cd /d "%CARLA_ROOT%"
start "CARLA 0.9.16 Performance" "%CARLA_ROOT%\CarlaUE4.exe" -quality-level=Low -carla-rpc-port=2000 -RenderOffScreen -nosound -benchmark -fps=30 -ResX=1600 -ResY=1000
