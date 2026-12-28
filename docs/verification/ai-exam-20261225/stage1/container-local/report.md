# 本机已安装容器协议验证

2026-12-25，在真实 Docker 中使用本机已经安装的不可变镜像 `redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe`。未下载、构建镜像；未连接 CARLA。测试文件为 `modules/algorithm_center/services/algorithm-service/tests/test_exam_container.py`。

候选是 BusyBox awk 透明 NDJSON 协议夹具，只从注册器固定 ASCII 输入取回合同头，输出 `control/1`、throttle 0、brake 1、steer 0。不是 Python 镜像、产品算法、第三方模型、仿真正式 Run 或真实 HIL。注册器、ContainerAdapter、Docker 进程、容器和清理均为实际调用，未替换为假实现。

## 最终结果

`results-fixed.xml`：4 passed / 0 skipped；四份同名 JSON 保留完整实际 Docker inspect、注册/体检/lease/请求/回执以及容器与卷释放结果。未设置 `AW_HIL_EXAM_CONTAINER_IMAGE` 时这四项按环境缺失跳过；本机本轮显式设置镜像，任何缺失或失败都不能跳过。

变更后仅回归相关 `test_exam_registry.py` 和 `test_exam_runtime_failures.py`：27 passed / 6 subtests，包含现有实际进程/故障/影子/服务权限路径。未重复无关前端或原生 CARLA 运行。`git diff --check` 对本轮 adapter、README 和测试通过。

- 三帧体检 1/2/3，第三帧使用重启后的独立真实容器，确认资源释放。
- lease warmup 后继续协议帧，Run/vehicle/frame/time 保持；正常释放和重复释放正确。
- 同一注册的两个 lease 同时运行不同 Run、帧 101/202；容器名和进程不同。并行返回各自身份；释放第一个后第二个继续帧 203，不相互销毁。
- 错帧返回 `frame_mismatch`，超时返回 `timeout`，原始候选 output 不可用；单独 runtime 安全停车回执 brake 1，容器随失败释放。
- 实际 inspect 验证 network none、rootfs readonly、CPU 1、memory 128 MiB、PID limit 64、CapDrop ALL、no-new-privileges、非 privileged、无 host bind mounts。
- Redis 镜像声明 `VOLUME /data`，Docker 会创建匿名可写卷；明确没有把 rootfs readonly 描述为所有卷只读。最终每个被检查的容器及自身匿名卷都已消失，`harnessCleanupRequired=false`。

## 发现与修复

初轮额外的“零 mounts”断言识别到镜像声明的匿名 `/data` 卷，`*.initial-mount-discovery.json` 保留原始发现。随后真实 timeout 暴露旧 adapter 使用 `docker rm -f` 会留下匿名卷；修复前夹具仅移除自己确切创建的匿名卷，不做全局 prune。另发现每个 adapter 都使用 registration ID 命名有同注册多实例冲突风险。

经主代理明确授权，仅修改 `infrastructure/exam_adapters.py` 的两个点：每个实例容器名追加 UUID；清理仅对自己的容器调用 `docker rm -f -v`。未改其他 adapter、时限、评价判据或 CARLA。最终四个真实容器测试要求容器/卷都自动释放，不能用夹具补清理冒充 adapter 成功。

本轮只证明这台机器与此镜像的协议/资源配置/生命周期行为。未证明任意或恶意镜像安全、跨主机、容器生产性能、算法质量或生产验收，`productionAccepted=false`。
