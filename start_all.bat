@echo off
rem AI-STAR CARLA Web Control 一键启动：CARLA（由后端自动拉起，轻量配置）→ 后端 → 前端 → 打开浏览器。
rem 用法：双击本文件即可。三个服务各开一个独立窗口，关闭对应窗口即停止该服务。
setlocal EnableExtensions
chcp 65001 >nul
set "ROOT=%~dp0"
if not defined CARLA_ROOT set "CARLA_ROOT=D:\CARLA\CARLA_0.9.16"
set "CARLA_TM_PORT=8100"
set "AISTAR_AUTO_START_CARLA=1"
set "AISTAR_AUTO_CONNECT_CARLA=1"

echo ==============================================
echo  AI-STAR CARLA Web Control 一键启动
echo ==============================================
echo.

rem ---- 1. 检查 CARLA ----
if not exist "%CARLA_ROOT%\CarlaUE4.exe" (
  if exist "%CARLA_ROOT%\WindowsNoEditor\CarlaUE4.exe" set "CARLA_ROOT=%CARLA_ROOT%\WindowsNoEditor"
)
if not exist "%CARLA_ROOT%\CarlaUE4.exe" (
  echo [错误] 找不到 CARLA：%CARLA_ROOT%\CarlaUE4.exe
  echo 请先把 CARLA_0.9.16 解压到 D:\CARLA\CARLA_0.9.16，或设置 CARLA_ROOT 环境变量后重试。
  pause
  exit /b 1
)
echo [1/4] CARLA 位置：%CARLA_ROOT%
echo       CARLA 将由后端自动启动（Epic 画质 + 离屏渲染，清晰度不降，只是不渲染无用的主窗口）。
echo.

rem ---- 2. 选择 Python ----
set "PY="
if exist "%ROOT%.venv312\Scripts\python.exe" set "PY=%ROOT%.venv312\Scripts\python.exe"
if not defined PY (
  for /f "delims=" %%p in ('where python 2^>nul') do if not defined PY set "PY=%%p"
)
if not defined PY (
  echo [错误] 找不到 Python。请安装 Python 3.12，或在项目根目录创建 .venv312 虚拟环境。
  pause
  exit /b 1
)
echo [2/4] Python：%PY%
"%PY%" -c "import fastapi, uvicorn, carla" >nul 2>&1
if errorlevel 1 (
  echo       后端依赖不完整，正在安装（仅首次需要）...
  "%PY%" -m pip install -r "%ROOT%backend\requirements.txt"
  if exist "%CARLA_ROOT%\PythonAPI\carla\dist\carla-0.9.16-cp312-cp312-win_amd64.whl" (
    "%PY%" -m pip install "%CARLA_ROOT%\PythonAPI\carla\dist\carla-0.9.16-cp312-cp312-win_amd64.whl"
  )
)
echo.

rem ---- 3. 启动后端 ----
echo [3/4] 启动后端（端口 8001）...
call :port_open 8001
if not errorlevel 1 (
  echo       后端已在运行，跳过启动。
) else (
  start "AI-STAR 后端" /d "%ROOT%backend" "%PY%" main.py
  call :wait_port 8001 30
  if errorlevel 1 (
    echo [错误] 后端 8001 端口 90 秒内未就绪，请查看“AI-STAR 后端”窗口里的报错。
    pause
    exit /b 1
  )
)
echo       后端就绪：http://127.0.0.1:8001
echo.

rem ---- 4. 启动前端 ----
echo [4/4] 启动前端（端口 5174）...
call :port_open 5174
if not errorlevel 1 (
  echo       前端已在运行，跳过启动。
) else (
  if not exist "%ROOT%frontend\node_modules" (
    echo       正在安装前端依赖（仅首次需要）...
    pushd "%ROOT%frontend" && call npm install & popd
  )
  start "AI-STAR 前端" /d "%ROOT%frontend" cmd /c npm run dev
  call :wait_port 5174 45
  if errorlevel 1 (
    echo [错误] 前端 5174 端口 135 秒内未就绪，请查看“AI-STAR 前端”窗口里的报错。
    pause
    exit /b 1
  )
)
echo       前端就绪：http://127.0.0.1:5174
echo.
echo 正在打开浏览器...
start http://127.0.0.1:5174
echo.
echo 全部启动完成。关闭本窗口不会停止服务；停止请关闭“AI-STAR 后端 / AI-STAR 前端 / CARLA”窗口。
exit /b 0

rem ============ 子程序 ============
:port_open
rem 检查端口是否已通：%1=端口，返回 0=通 1=不通
powershell -NoProfile -Command "if (Test-NetConnection -ComputerName 127.0.0.1 -Port %~1 -InformationLevel Quiet) { exit 0 } else { exit 1 }" >nul 2>&1
exit /b %errorlevel%

:wait_port
rem 等端口：%1=端口 %2=次数（每次约 3 秒），返回 0=通 1=超时
set "WP_PORT=%~1"
set /a "WP_LEFT=%~2"
:wait_port_loop
call :port_open %WP_PORT%
if not errorlevel 1 exit /b 0
set /a WP_LEFT-=1
if %WP_LEFT% leq 0 exit /b 1
timeout /t 2 /nobreak >nul
goto :wait_port_loop
