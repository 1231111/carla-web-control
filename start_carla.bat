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
start "CARLA 0.9.16" "%CARLA_ROOT%\CarlaUE4.exe" -quality-level=Epic -carla-rpc-port=2000 -windowed -ResX=1920 -ResY=1200
