# 场景编辑器使用流程

流程：准备道路 → 登记真实 Actor 资产 → 三维视口编排 → 保存并独立读回 → 离线导出 XOSC/XODR → GPU 工作站执行 CARLA 验证 → 生成逐项 PASS/FAIL 报告。

```mermaid
flowchart LR
  A[准备道路] --> B[登记真实 Actor 资产]
  B --> C[三维视口编排]
  C --> D[保存并独立读回]
  D --> E[离线导出 XOSC/XODR]
  E --> F[GPU 工作站执行 CARLA 验证]
  F --> G[逐项 PASS/FAIL 报告]
```

| 步骤 | 操作 | 得到什么 | 当前真实性边界 |
| --- | --- | --- | --- |
| 准备道路 | 从主平台目录选择 OpenDRIVE，或使用已登记模板生成后按摘要绑定 | 唯一道路原件、材料 μ 分段和三维预览 | 已通过离线结构/材料校验；未证明 CARLA 已加载 |
| 登记资产 | 选择主平台资产的精确版本，核对许可证、尺寸、坐标声明和制作包 | 可摆放的车辆、行人、交通灯或障碍物版本 | Blender 离线制作包已复读；蓝图生成待 CARLA 真机 |
| 三维视口编排 | 拖拽位姿、航向、速度、路线点、环境和可支持字段；使用撤销/重做 | 可序列化 SceneDocument/1 草稿 | 行为动作若无确定导出语义会被拒绝，不伪造执行 |
| 保存并读回 | 点击保存，等待条件写入、独立 GET 和摘要核对完成 | 主平台唯一场景库中的不可变版本 | 保存正确不等于 Run 已创建或引擎已运行 |
| 离线导出 | 生成 scene.xosc、可选 road.xodr 和 manifest.json | 带版本、SHA 和资产清单的导出包 | ESMINI_BIN 未配置时明确 not-configured |
| GPU 真机验证 | 准备已冻结的制作场景任务，用 tools/carla_import_verify.py 访问主平台正式 Run 接口 | 原 Run、唯一租约、准备、Actor/环境/等效 μ 回读、有限算法步、清理和释放的逐项报告 | Python 标准库客户端；原生 SDK 只由运行时持有；真机未跑仍未验，productionAccepted 始终为 false |

部署使用 tools/editor.py 的 install、test、build、pack-source、pack-runtime、verify、activate 和 rollback。运行包默认监听本机 127.0.0.1:8010，通过受信反向代理提供身份认证；不把端口直接暴露给未受信客户端。

发布前保存源码包、运行包、SHA-256、MANIFEST.json、切换前后 active.json、测试日志和启动日志。回滚先停止新实例并确认端口释放，再执行 tools/editor.py rollback --state <state>；回滚只切换编辑器版本，不迁移或回写主平台场景库。

真机验证命令须在已获准的隔离 GPU 窗口使用。先在主平台保存 `single-ai` 任务，冻结场景版本、算法版本与制作闭包；工具不会代建任务或临时覆盖蓝图、参数。将下例任务编号换为已保存的真实编号，平台地址使用主平台或可信入口，8010 是编辑服务。

```powershell
python tools/carla_import_verify.py --platform-url http://127.0.0.1:8000 --task-id SAVED_TASK_ID --steps 20 --report new-run-verification.json
```

两种发布包都包含该工具，`python tools/carla_import_verify.py --help` 可在主仓之外直接运行，无需安装 CARLA Python API。认证头由部署入口提供的 JSON 文件经 `--headers-file` 读取，或从 `AW_HIL_VERIFY_HEADERS` 环境变量读取；不把凭据写在命令参数或报告中。这不证明当前部署已具备可信身份入口。

报告区分 `engineVerified`、`cleanupVerified` 与 `leaseReleased`。返回码 0 要求准备证据、实际算法步、原生恢复和释放全部通过；1 表示验证失败或未知；2 表示配置或报告写入错误。既有报告不覆盖。报告随检查和原 Run 回读原子更新，保留业务 `runRecordId`、引擎 `runId`、原未决 command/request、租约和逐项证据。

每个写操作只发送一次。初始化可能先返回 pending，脚本只 GET 同一 Run 的 `/api/v1/engine/run/{runRecordId}/reconcile`；缺回执不证明未执行。未决结果不再生成世界、不追加未知步、不盲重发停止或释放。部分准备失败仅在平台回读证明原命令已终态、原租约空闲并明确要求受限清理时尝试一次安全退出；已证明完全未写的预检拒绝只释放原租约。失败仍为失败，安全退出单独留证。未知结果超出查询窗口后保留报告，继续通过原 Run 的详情与 reconcile 路径核对，不重新运行创建命令。
