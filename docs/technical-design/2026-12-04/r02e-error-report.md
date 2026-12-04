# 项目/场景报错与TrafficManager端口隔离

用户截图显示`HTTP500 /api/v1/projects`和`/api/v1/scenarios`。现场最初两请求均是Vite返回的空`text/plain` 500；当时没有8000管理HTTP监听，8001及真实工作站正常。

本轮按正常同一方式执行8000 Start-Process启动请求，再次被工具自动审批拒绝（仅`blocked by policy`，未给具体原因），命令未执行，未换路径或端口绕过。随后观测到8000端口于15:28:40被8001同PID21224建立非HTTP监听，请求不返回HTTP而超时；不能把“端口已监听”误当管理服务已启动。

检查发现两处独立端口冲突风险：

- 8001旧控制/安全停车的`set_autopilot(False)`遗漏TM端口，CARLA默认会使用8000；同进程现8000监听与该风险一致，但没有通过真实TM调用/关闭实验确认，未冒称已证明监听的内部组件类型。
- 平台旧CARLAAdapter将`_tm_port`硬编码8000，会在显式旧adapter连接时与业务HTTP冲突。本轮没有调用旧adapter连接真实世界。

修复：

- 所有8001自动驾驶禁用/手动接管/安全停车调用显式传`state.traffic_manager_port`或service注入的同一端口。
- 两端TM默认8100，读取`CARLA_TM_PORT`且拒8000/8001/非法端口；网关备用端口搜索跳过HTTP保留端口。未停止真实TM或重建世界。
- Vite管理代理默认改127.0.0.1，消除localhost地址族歧义；只在proxy transport error时输出503 JSON与`management_service_unavailable`，未知代理错误502，真实upstream HTTP500不改写。非HTTP上游代理等待上限12秒。
- 前端只根据明确503标记提示管理业务服务不可达；真实500/409/其它503保留原业务原因。错误body只读取一次，AbortError保持取消语义，无自动重试/备用数据/假列表。

文件：`apps/sim-workstation/dev-proxy.ts`、`vite.config.ts`、`src/api.ts`、新增两份错误/代理测试；`backend/bootstrap.py`、`application/ego_vehicle_control_service.py`、`shared/config.py`、`infrastructure/carla/traffic_manager_adapter.py`、对应门禁/端口测试；平台`app/carla_adapter.py`及隔离测试。

验证：前端代理/API/项目/场景接口相关26/26通过；网关端口/门禁23/23通过；平台端口及映射9/9通过，均未启动验收监听或连接真实TM。构建日志`r02e-build.log`，现场代理结果`r02e-proxy-errors.json`。具体最终结果以日志为准。

后端完整回归380/380，35.325秒；Vue类型检查与生产构建通过，14.42秒，保留既有chunk体积提示。真实项目请求在现非HTTP占端口条件下已于代理12秒截止后返回503 JSON，不再无限等待/空500；没有据此声称服务恢复。

管理服务尚未恢复，项目/场景数据读取仍不可用，不能把500改成准确503当作业务恢复成功。当前正常8001仍加载旧代码，后端端口修复需正常重载后才生效；受阻部署步骤见`manual-recovery.md`。CARLA页内连接/驾驶控制与管理业务来源分开，已连接时不应重复启动或连接。
