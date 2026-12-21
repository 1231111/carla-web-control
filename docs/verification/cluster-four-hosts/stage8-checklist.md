# 阶段8 四机联调验收清单（2026-12-21）

状态：离线预检已备（`deploy/cluster/verify_offline.py`）；四机真机联调**未验**，
`productionAccepted=false` 不变。以下每项须在 S1/I1/C1/L1 真机上留证后才可勾选。

## 离线预检（本机可跑）

- [x] 八服务 release.json 契约戳记与 cluster_runtime 字节一致
- [x] 八服务打包输入完整（release_inputs 校验）
- [x] env 示例绑定端口无冲突
- [x] 阶段5 单写者守卫：local 放行、data-plane 拒绝本地写

运行：`python deploy/cluster/verify_offline.py`

## 真机联调（未验，逐项留证）

| # | 项目 | 判定 | 证据 |
|---|---|---|---|
| 1 | 四机部署：S1 platform+simulation、I1 algorithm+cloud、C1 ingest+replay+replicate、L1 archive 按 release 包独立安装 | 各服务 capabilities ready、contractVersion=aw-hil.cluster/1 | 待真机 |
| 2 | 网络时延：S1→I1 制动单帧、S1→C1 逐包摄入 | 招标硬指标在集群硬件实测（单机不作数） | 待真机 |
| 3 | 吞吐：C1 摄入持续写入、C1→L1 复制 | 不丢包、队列不溢出、封存回执齐全 | 待真机 |
| 4 | 断电恢复：C1/L1 写入中途断电 | manifest 发布点语义成立，未发布包不可见，已发布包 sha 校验通过 | 待真机 |
| 5 | 数据面切换：AW_HIL_DATA_WRITER=data-plane 后 platform 本地写被拒、只读聚合正常 | 409 拒绝 + data-plane 状态 ready | 待真机 |
| 6 | 真实引擎：CARLA 1.0 五轮制动复验（阶段6/7 改动后） | 与既有五轮基线一致 | 待 GPU 机 |
| 7 | 真实 HIL：域控台架接入 | 虚拟传感器→真域控→控制回注闭环 | 待台架 |
| 8 | 全新服务器依赖安装：按各包 requirements 在干净环境安装 | 无缺失/版本冲突（simulation fastapi 0.115.6 与其余 0.165.0 漂移待升级回归） | 待真机 |

## 遗留（阶段7 未完部分）

- `backend/` 未整删：81 历史测试、45 scripts、Chaos 采集器、感知离线工具、
  `backend/data` 现场数据身份仍在；启动器已改道 simulation-service，
  examples 已迁出。整删前须逐项迁移测试/scripts 并完成真机五轮复验。
- simulation fastapi 升 0.165.0 需全量回归，未做。
