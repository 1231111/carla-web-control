@echo off
rem AW-HIL one-click launcher: backend :8000 + frontend :5173, then opens the browser.
rem Usage:
rem   Double-click this file               Demo mode (default, no GPU needed, DEMO data only)
rem   Run with argument "demo"             Same as above
rem   Run with argument "carla"            CARLA mode (starts local CARLA 0.9.16, backend auto-connects)
rem Each service opens in its own window; close a window to stop that service.
rem NOTE: this file must stay pure ASCII (no BOM, no non-ASCII characters).
rem A UTF-8 BOM plus Chinese text breaks cmd.exe parsing and can make the
rem script call itself in a loop. Keep all messages in English.
setlocal EnableExtensions
set "ROOT=%~dp0"
set "MODE=demo"
if /i "%~1"=="carla" set "MODE=carla"
if /i "%~1"=="demo" set "MODE=demo"
if not "%~1"=="" if /i not "%~1"=="carla" if /i not "%~1"=="demo" (
  echo Unknown argument: %~1. Use demo or carla.
  pause
  exit /b 1
)
if not defined CARLA_ROOT set "CARLA_ROOT=D:\CARLA\CARLA_0.9.16"

echo ==============================================
echo  AW-HIL one-click launcher (%MODE% mode)
echo ==============================================
echo.

rem ---- 1. Check Python / Node ----
set "PY="
if exist "%ROOT%.venv\Scripts\python.exe" set "PY=%ROOT%.venv\Scripts\python.exe"
if not defined PY (
  for /f "delims=" %%p in ('where python 2^>nul') do if not defined PY set "PY=%%p"
)
if not defined PY (
  echo [ERROR] Python not found. Please install Python 3.12 and retry.
  pause
  exit /b 1
)
echo [1/5] Python: %PY%
where node >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Node.js not found. Please install Node 24 and retry.
  pause
  exit /b 1
)
for /f "delims=" %%v in ('node --version 2^>nul') do echo       Node: %%v
echo.

rem ---- 2. Backend venv and dependencies (first run only) ----
if not exist "%ROOT%.venv\Scripts\python.exe" (
  echo [2/5] Creating virtual environment .venv ...
  "%PY%" -m venv "%ROOT%.venv"
  if errorlevel 1 (
    echo [ERROR] Failed to create the virtual environment.
    pause
    exit /b 1
  )
)
set "PY=%ROOT%.venv\Scripts\python.exe"
"%PY%" -c "import fastapi, uvicorn" >nul 2>&1
if errorlevel 1 (
  echo [2/5] Installing backend dependencies (first run only) ...
  "%PY%" -m pip install -r "%ROOT%services\platform-api\requirements.txt"
  if errorlevel 1 (
    echo [ERROR] Backend dependency install failed. See the error above.
    pause
    exit /b 1
  )
) else (
  echo [2/5] Backend dependencies ready.
)
echo.

rem ---- 3. CARLA mode: start the CARLA server ----
if "%MODE%"=="carla" (
  if not exist "%CARLA_ROOT%\CarlaUE4.exe" (
    if exist "%CARLA_ROOT%\WindowsNoEditor\CarlaUE4.exe" set "CARLA_ROOT=%CARLA_ROOT%\WindowsNoEditor"
  )
  if not exist "%CARLA_ROOT%\CarlaUE4.exe" (
    echo [ERROR] CARLA not found: %CARLA_ROOT%\CarlaUE4.exe
    echo Extract CARLA_0.9.16 to D:\CARLA\CARLA_0.9.16, or set the CARLA_ROOT environment variable and retry.
    pause
    exit /b 1
  )
  echo [3/5] CARLA location: %CARLA_ROOT%
  call :port_open 2000
  if not errorlevel 1 (
    echo       CARLA is already running, skipping start.
  ) else (
    echo       Starting CARLA server (Epic quality + offscreen rendering) ...
    start "CARLA 0.9.16" "%CARLA_ROOT%\CarlaUE4.exe" -quality-level=Epic -carla-rpc-port=2000 -RenderOffScreen -nosound -benchmark -fps=30 -ResX=1280 -ResY=720
    call :wait_port 2000 60
    if errorlevel 1 (
      echo [ERROR] CARLA port 2000 was not ready within 180 seconds. Check the "CARLA 0.9.16" window for errors.
      pause
      exit /b 1
    )
    echo       CARLA ready: 127.0.0.1:2000
  )
) else (
  echo [3/5] Demo mode: CARLA will not be started.
)
echo.

rem ---- 4. Start the backend ----
echo [4/5] Starting backend (port 8000) ...
call :port_open 8000
if not errorlevel 1 (
  echo       Backend is already running, skipping start.
) else (
  if "%MODE%"=="carla" (
    start "AW-HIL Backend" cmd /k "cd /d ""%ROOT%services\platform-api"" && set AW_HIL_ADAPTER=carla && ""%ROOT%.venv\Scripts\uvicorn.exe"" app.main:app --host 0.0.0.0 --port 8000 --reload"
  ) else (
    start "AW-HIL Backend" cmd /k "cd /d ""%ROOT%services\platform-api"" && ""%ROOT%.venv\Scripts\uvicorn.exe"" app.main:app --host 0.0.0.0 --port 8000 --reload"
  )
  call :wait_port 8000 30
  if errorlevel 1 (
    echo [ERROR] Backend port 8000 was not ready within 90 seconds. Check the "AW-HIL Backend" window for errors.
    pause
    exit /b 1
  )
)
echo       Backend ready: http://127.0.0.1:8000/health
echo.

rem ---- 5. Start the frontend ----
echo [5/5] Starting frontend (port 5173) ...
call :port_open 5173
if not errorlevel 1 (
  echo       Frontend is already running, skipping start.
) else (
  if not exist "%ROOT%apps\sim-workstation\node_modules" (
    echo       Installing frontend dependencies (first run only) ...
    pushd "%ROOT%apps\sim-workstation" && call npm install & popd
  )
  start "AW-HIL Frontend" cmd /k "cd /d ""%ROOT%apps\sim-workstation"" && npm run dev"
  call :wait_port 5173 45
  if errorlevel 1 (
    echo [ERROR] Frontend port 5173 was not ready within 135 seconds. Check the "AW-HIL Frontend" window for errors.
    pause
    exit /b 1
  )
)
echo       Frontend ready: http://127.0.0.1:5173/sim-workstation
echo.
echo Opening the browser ...
start http://127.0.0.1:5173/sim-workstation
echo.
echo All started. Closing this window does not stop the services; close the "AW-HIL Backend / AW-HIL Frontend" windows to stop them (CARLA mode: also close the "CARLA 0.9.16" window).
if "%MODE%"=="carla" echo Tip: check http://127.0.0.1:8000/api/v1/engine/status for "adapter": "carla" and "connected": true.
exit /b 0

rem ============ Subroutines ============
:port_open
rem Check whether a port is open: %1=port, returns 0=open 1=closed
powershell -NoProfile -Command "if (Test-NetConnection -ComputerName 127.0.0.1 -Port %~1 -InformationLevel Quiet) { exit 0 } else { exit 1 }" >nul 2>&1
exit /b %errorlevel%

:wait_port
rem Wait for a port: %1=port %2=tries (about 3 seconds each), returns 0=ready 1=timeout
set "WP_PORT=%~1"
set /a "WP_LEFT=%~2"
:wait_port_loop
call :port_open %WP_PORT%
if not errorlevel 1 exit /b 0
set /a WP_LEFT-=1
if %WP_LEFT% leq 0 exit /b 1
timeout /t 2 /nobreak >nul
goto :wait_port_loop
