@echo off
setlocal
set "CARLA_ROOT=D:\CARLA\CARLA_0.9.16"
if not exist "%CARLA_ROOT%\CarlaUE4.exe" (
  if exist "%CARLA_ROOT%\WindowsNoEditor\CarlaUE4.exe" set "CARLA_ROOT=%CARLA_ROOT%\WindowsNoEditor"
)
if not exist "%CARLA_ROOT%\CarlaUE4.exe" (
  echo CARLA executable not found. Expected D:\CARLA\CARLA_0.9.16\CarlaUE4.exe
  echo Please finish extracting CARLA_0.9.16.zip first.
  pause
  exit /b 1
)
cd /d "%CARLA_ROOT%"
rem 默认用轻量配置：Low 画质 + 离屏渲染。Epic + 窗口 1920x1200 在核显/Intel Arc
rem 等弱显卡上会把 GPU 占满导致整机卡死；要高画质请用 start_carla_balanced.bat。
start "CARLA 0.9.16" "%CARLA_ROOT%\CarlaUE4.exe" -quality-level=Low -carla-rpc-port=2000 -RenderOffScreen -nosound -benchmark -fps=20 -ResX=1280 -ResY=720
