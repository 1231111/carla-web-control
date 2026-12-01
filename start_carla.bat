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
rem 画质保持 Epic（传感器画面清晰度不降），离屏渲染去掉无用的主窗口渲染开销。
rem 之前 Epic + 窗口 1920x1200 会把 GPU 占满导致整机卡死；弱显卡请用 start_carla_performance.bat（Low 离屏）。
start "CARLA 0.9.16" "%CARLA_ROOT%\CarlaUE4.exe" -quality-level=Epic -carla-rpc-port=2000 -RenderOffScreen -nosound -benchmark -fps=30 -ResX=1280 -ResY=720
