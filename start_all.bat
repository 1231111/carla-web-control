@echo off
rem AW-HIL 自动驾驶人工智能在环测试平台 一键启动：后端 :8000 + 前端 :5173 → 打开浏览器。
rem 用法：
rem   双击 start_all.bat        Demo 模式（默认，不用 GPU，仿真数据均为 DEMO）
rem   start_all.bat demo        同上
rem   start_all.bat carla       CARLA 模式（先起本机 CARLA 0.9.16，再起后端自动连接）
rem 三个服务各开一个独立窗口，关闭对应窗口即停止该服务。
setlocal EnableExtensions
chcp 65001 >nul
set "ROOT=%~dp0"
set "MODE=demo"
if /i "%~1"=="carla" set "MODE=carla"
if /i "%~1"=="demo" set "MODE=demo"
if not "%~1"=="" if /i not "%~1"=="carla" if /i not "%~1"=="demo" (
  echo 未知参数：%~1，可用：demo 或 carla
  pause
  exit /b 1
)
if not defined CARLA_ROOT set "CARLA_ROOT=D:\CARLA\CARLA_0.9.16"

echo ==============================================
echo  AW-HIL 一键启动（%MODE% 模式）
echo ==============================================
echo.

rem ---- 1. 检查 Python / Node ----
set "PY="
if exist "%ROOT%.venv\Scripts\python.exe" set "PY=%ROOT%.venv\Scripts\python.exe"
if not defined PY (
  for /f "delims=" %%p in ('where python 2^>nul') do if not defined PY set "PY=%%p"
)
if not defined PY (
  echo [错误] 找不到 Python。请安装 Python 3.12 后重试。
  pause
  exit /b 1
)
echo [1/5] Python：%PY%
where node >nul 2>&1
if errorlevel 1 (
  echo [错误] 找不到 Node.js。请安装 Node 24 后重试。
  pause
  exit /b 1
)
for /f "delims=" %%v in ('node --version 2^>nul') do echo       Node：%%v
echo.

rem ---- 2. 后端虚拟环境与依赖（仅首次需要）----
if not exist "%ROOT%.venv\Scripts\python.exe" (
  echo [2/5] 创建虚拟环境 .venv ...
  "%PY%" -m venv "%ROOT%.venv"
  if errorlevel 1 (
    echo [错误] 创建虚拟环境失败。
    pause
    exit /b 1
  )
)
set "PY=%ROOT%.venv\Scripts\python.exe"
"%PY%" -c "import fastapi, uvicorn" >nul 2>&1
if errorlevel 1 (
  echo [2/5] 正在安装后端依赖（仅首次需要）...
  "%PY%" -m pip install -r "%ROOT%services\platform-api\requirements.txt"
  if errorlevel 1 (
    echo [错误] 后端依赖安装失败，请查看上方报错。
    pause
    exit /b 1
  )
) else (
  echo [2/5] 后端依赖已就绪。
)
echo.

rem ---- 3. CARLA 模式：启动 CARLA 服务器 ----
if "%MODE%"=="carla" (
  if not exist "%CARLA_ROOT%\CarlaUE4.exe" (
    if exist "%CARLA_ROOT%\WindowsNoEditor\CarlaUE4.exe" set "CARLA_ROOT=%CARLA_ROOT%\WindowsNoEditor"
  )
  if not exist "%CARLA_ROOT%\CarlaUE4.exe" (
    echo [错误] 找不到 CARLA：%CARLA_ROOT%\CarlaUE4.exe
    echo 请先把 CARLA_0.9.16 解压到 D:\CARLA\CARLA_0.9.16，或设置 CARLA_ROOT 环境变量后重试。
    pause
    exit /b 1
  )
  echo [3/5] CARLA 位置：%CARLA_ROOT%
  call :port_open 2000
  if not errorlevel 1 (
    echo       CARLA 已在运行，跳过启动。
  ) else (
    echo       正在启动 CARLA 服务器（Epic 画质 + 离屏渲染）...
    start "CARLA 0.9.16" "%CARLA_ROOT%\CarlaUE4.exe" -quality-level=Epic -carla-rpc-port=2000 -RenderOffScreen -nosound -benchmark -fps=30 -ResX=1280 -ResY=720
    call :wait_port 2000 60
    if errorlevel 1 (
      echo [错误] CARLA 2000 端口 180 秒内未就绪，请查看“CARLA 0.9.16”窗口里的报错。
      pause
      exit /b 1
    )
    echo       CARLA 就绪：127.0.0.1:2000
  )
) else (
  echo [3/5] Demo 模式：不启动 CARLA。
)
echo.

rem ---- 4. 启动后端 ----
echo [4/5] 启动后端（端口 8000）...
call :port_open 8000
if not errorlevel 1 (
  echo       后端已在运行，跳过启动。
) else (
  if "%MODE%"=="carla" (
    start "AW-HIL 后端" cmd /k "cd /d ""%ROOT%services\platform-api"" && set AW_HIL_ADAPTER=carla && ""%ROOT%.venv\Scripts\uvicorn.exe"" app.main:app --host 0.0.0.0 --port 8000 --reload"
  ) else (
    start "AW-HIL 后端" cmd /k "cd /d ""%ROOT%services\platform-api"" && ""%ROOT%.venv\Scripts\uvicorn.exe"" app.main:app --host 0.0.0.0 --port 8000 --reload"
  )
  call :wait_port 8000 30
  if errorlevel 1 (
    echo [错误] 后端 8000 端口 90 秒内未就绪，请查看“AW-HIL 后端”窗口里的报错。
    pause
    exit /b 1
  )
)
echo       后端就绪：http://127.0.0.1:8000/health
echo.

rem ---- 5. 启动前端 ----
echo [5/5] 启动前端（端口 5173）...
call :port_open 5173
if not errorlevel 1 (
  echo       前端已在运行，跳过启动。
) else (
  if not exist "%ROOT%apps\sim-workstation\node_modules" (
    echo       正在安装前端依赖（仅首次需要）...
    pushd "%ROOT%apps\sim-workstation" && call npm install & popd
  )
  start "AW-HIL 前端" cmd /k "cd /d ""%ROOT%apps\sim-workstation"" && npm run dev"
  call :wait_port 5173 45
  if errorlevel 1 (
    echo [错误] 前端 5173 端口 135 秒内未就绪，请查看“AW-HIL 前端”窗口里的报错。
    pause
    exit /b 1
  )
)
echo       前端就绪：http://127.0.0.1:5173/sim-workstation
echo.
echo 正在打开浏览器...
start http://127.0.0.1:5173/sim-workstation
echo.
echo 全部启动完成。关闭本窗口不会停止服务；停止请关闭“AW-HIL 后端 / AW-HIL 前端”窗口（CARLA 模式另有关闭“CARLA 0.9.16”窗口）。
if "%MODE%"=="carla" echo 提示：用 http://127.0.0.1:8000/api/v1/engine/status 确认 "adapter": "carla" 且 "connected": true。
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
