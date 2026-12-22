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
| GPU 真机验证 | 在有 CARLA Python API 的 GPU 工作站运行 tools/carla_import_verify.py | 连接、道路、蓝图、Actor 回读、清理的逐项报告 | 未执行前不得写通过；productionAccepted 始终为 false |

部署使用 tools/editor.py 的 install、test、build、pack-source、pack-runtime、verify、activate 和 rollback。运行包默认监听本机 127.0.0.1:8010，通过受信反向代理提供身份认证；不把端口直接暴露给未受信客户端。

发布前保存源码包、运行包、SHA-256、MANIFEST.json、切换前后 active.json、测试日志和启动日志。回滚先停止新实例并确认端口释放，再执行 tools/editor.py rollback --state <state>；回滚只切换编辑器版本，不迁移或回写主平台场景库。
