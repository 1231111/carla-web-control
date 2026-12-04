# 恢复当前CARLA会话与业务服务

2026-12-04 18:00 更新：Windows 日常启动请直接双击仓库根目录的 `start_all.bat`。本机已成功恢复管理服务与执行网关，重复启动复用了全部服务。下列记录及命令保留用于核对早期故障；默认启动流程已收录在 [README](../../../README.md)。

R01软件测试和构建已经通过。自动部署过程中，原8000/8001停止后，新后台启动被自动安全策略以`blocked by policy`拒绝，未提供具体原因；启动命令没有执行。当前CARLA原进程13404保持运行，已验证保存的世界为`13359419336507122940`、ego34、camera42、collision35、LiDAR36、Radar37、GNSS38、IMU39。

以下命令供用户在本机PowerShell手动执行。新旧后台不能同时监听同一传感器。保留CARLA窗口和进程；不要点击重启引擎或生成场景。若CARLA世界已经被外部重建，恢复校验会失败，应保留错误，不能自动创建备用场景。

## 2026-12-04 R02d最新状态与一次性恢复

本次用户明确授权后，8001已实际启动成功（监听PID21224），恢复同一world/ego34/camera42/5种原生传感器与S640；Vue5173仍在。随后8000启动以及8001加载后续闭环修复的重载命令均被工具自动审批以`blocked by policy`拒绝，没有具体原因，整条命令未执行。当前8001仍正常运行已加载的R02c代码；不能把下述R02d新接口称已加载。

本机已有服务间随机密钥文件`%LOCALAPPDATA%\AI-STAR\runtime\execution-key.txt`，不在仓库、不在日志中显示。用户可在本机PowerShell执行以下两组命令完成被拒绝的部署步骤；无需停止CARLA。请先关闭已有8000（若自行启动过），避免双服务；8001仅在当前源核对且执行能力仍关闭时重新加载。

```powershell
cd 'D:\AI-STAR v1\carla-web-control\backend'
$current = Invoke-RestMethod 'http://127.0.0.1:8001/api/engine/session'
if ($current.source.worldId -ne '13359419336507122940' -or $current.source.egoId -ne 34 -or $current.capabilities.runLifecycle) { throw '当前来源/执行状态变化，请先核对，未停止服务' }
$listener = Get-NetTCPConnection -LocalPort 8001 -State Listen | Select-Object -First 1
Stop-Process -Id $listener.OwningProcess
$env:AISTAR_RESUME_SESSION_FILE='D:\AI-STAR v1\carla-web-control\docs\technical-design\2026-12-04\r01-session-resume.json'
$env:AISTAR_AUTO_START_CARLA='0'
$env:AISTAR_AUTO_CONNECT_CARLA='0'
$env:AISTAR_CAMERA_MODEL='yolox_s'
$env:AISTAR_CAMERA_INTRA_THREADS='4'
$env:AISTAR_ENABLE_RUN_EXECUTION='1'
$env:AW_HIL_CARLA_EXECUTION_KEY=[IO.File]::ReadAllText((Join-Path $env:LOCALAPPDATA 'AI-STAR\runtime\execution-key.txt')).Trim()
& '..\.venv312\Scripts\python.exe' -u main.py
```

另一个PowerShell：

```powershell
cd 'D:\AI-STAR v1\carla-web-control\services\platform-api'
$env:AW_HIL_ADAPTER='demo'
$env:AW_HIL_CARLA_GATEWAY_URL='http://127.0.0.1:8001'
$env:AW_HIL_ENABLE_GATEWAY_EXECUTION='1'
$env:AW_HIL_CARLA_EXECUTION_KEY=[IO.File]::ReadAllText((Join-Path $env:LOCALAPPDATA 'AI-STAR\runtime\execution-key.txt')).Trim()
& '..\..\.venv312\Scripts\python.exe' -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`AW_HIL_ADAPTER=demo`仅隔离旧适配器，当前CARLA真实Run明确选择`carla-gateway`走8001，绝不连接旧CARLAAdapter。加载成功后在CARLA工作站内展开运行控制，显式捕获场景、登记PID基准、创建/初始化/启动再运行有界基准循环。不会自动操纵车辆。PID使用道路/Actor真值，不能当作外部AI或20Hz性能验收。当前真实场景捕获和70项准备已只读实测通过；完整执行尚待新服务加载后的现场确认。

以下为历史R01仅恢复观察的命令，执行开关保持关闭，供参考。

## 第一个PowerShell启动8001

```powershell
cd "D:\AI-STAR v1\carla-web-control\backend"
$env:AISTAR_RESUME_SESSION_FILE = "D:\AI-STAR v1\carla-web-control\docs\technical-design\2026-12-04\r01-session-resume.json"
$env:AISTAR_AUTO_START_CARLA = "0"
$env:AISTAR_AUTO_CONNECT_CARLA = "0"
$env:AISTAR_CAMERA_MODEL = "yolox_s"
$env:AISTAR_CAMERA_INTRA_THREADS = "4"
& "..\.venv312\Scripts\python.exe" -u main.py
```

保持该窗口运行。应看到会话接管完成及8001监听；错误时不要继续使用另一个adapter连接世界。

## 第二个PowerShell启动8000

```powershell
cd "D:\AI-STAR v1\carla-web-control\services\platform-api"
$env:AW_HIL_ADAPTER = "demo"
$env:AW_HIL_CARLA_GATEWAY_URL = "http://127.0.0.1:8001"
& "..\..\.venv312\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`AW_HIL_ADAPTER=demo`保留旧管理Run的来源标识和隔离测试，不把其当作真实Run；新增网关观察通过8001读取真实会话。不要将该值改为旧`carla`适配器来接管当前世界，因为旧适配器会加载地图和修改时钟。

## 第三个PowerShell只读核对

```powershell
Invoke-RestMethod "http://127.0.0.1:8001/api/engine/session" | ConvertTo-Json -Depth 8
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/engine/gateway" | ConvertTo-Json -Depth 9
```

应看到`schemaVersion=1.0`、`engine=carla`及匹配的world/ego/camera。`executionReady=false`和Run/同步执行/归档能力false是R01真实边界，不能改为true掩盖尚未完成的执行链。

Vue开发服务5173未在本轮停止。刷新`http://127.0.0.1:5173/closed-loop`可查看“管理任务与仿真会话”中的正式契约核验；`/sim-workstation`保留原工作站。真实接口/页面尚待手动恢复后复核，不能用隔离测试代替上线验证。
