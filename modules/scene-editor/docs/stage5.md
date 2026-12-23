# 阶段 5：场景文档编排画布（收敛报告）

本阶段已完成软件门禁，`engineVerified=false`、`productionAccepted=false`。本阶段没有启动 CARLA、没有接入 ScenarioRunner/esmini 执行，也没有改变 Run、租约、动力学或云控语义。

## 完成项

- 独立场景编排模块使用 `SceneDocument/1`、`ActorAsset/1`、`RoadReference/1`，主平台场景库仍是唯一权威存储。
- 真实资产按精确资产版本、GLB 摘要和坐标声明加载；无坐标、不可用制作包、`placementReady=false` 的版本不能摆放。
- 道路从主平台原件目录按 SHA 绑定；平台写端复算原件摘要和真实材料，唯一从零开始的车道段、几何、可行驶车道和 μ 分段均在保存前校验。存储缺失返回 422，读盘不可用返回 503，未知结果不自动重发。
- 场景创建、保存、独立目标 GET 读回、列表重开、同身份条件更新、不可变历史、旧档案逐项迁移为新身份均已通过真实双服务链。
- 页面支持车辆、行人、交通灯等真实资产选择，位姿、速度、路线点、行为、触发、天气、路面 μ、时长编辑，以及撤销/重做、复制、多选、对齐、取消和异步故障清理。
- 资产坐标人工审核要求明确前向、上向、原点和依据，平台补记审计人/时间；Blender 制作包坐标只读，四项 CARLA 不可写动力学参数未改为可编辑假象。

## 证据与测试

| 检查 | 结果 | 证据 |
|---|---:|---|
| 模块 API | 241 passed | `evidence/stage5-final-api.txt` |
| Web 单元/组件 | 201 passed | `evidence/stage5-final-web.txt` |
| Web 类型检查与生产构建 | passed | `evidence/stage5-final-build.txt` |
| 真实浏览器双服务全链 | passed，0 pageerror | `C:/Users/abc/.codex/scene-authoring-program/stage5-web-audit/results.json` |
| 真实三份 S4 资产坐标复读 | passed | `C:/Users/abc/.codex/scene-authoring-program/stage5-web-audit/review-three-bundle-frames.json` |
| 道路平台守卫与模块边界复核 | passed | `C:/Users/abc/.codex/scene-authoring-program/stage5-web-audit/review-road-guard.json` |
| 平台新增道路故障测试 | 2 passed | 本阶段定向 unittest 输出；全量日志中的既有失败仍单列 |
| 100 Actor 浏览器观测 | 已测，非招标性能门禁 | `C:/Users/abc/.codex/scene-authoring-program/tools/stage5-viewport/manifest.json` |

浏览器链路包含创建→独立读回→重开→同身份 PUT→v1 历史保护→legacy 显式迁移；强刷 503 清除旧模型、取消保留原表单、人工坐标空值拒绝及填充后 v2 读回均已实测。离线视口观测不代表 CARLA 运行或集群招标指标。

## 平台全量回归边界

候选平台全量为 887 项，仍保留基线已有 13 个断言失败和 1 个既有 `httpx2` 导入错误；没有把这些失败改判定或混入场景模块结论。失败日志：`evidence/stage5-final-platform.txt`。新增场景模块 API/Web/build 检查没有新增失败。

## 回滚与交付

阶段 5 候选树为 `C:/Users/abc/AppData/Local/Temp/awhil-scene-s5-1797904851171`，逐文件同步清单为 `C:/Users/abc/.codex/scene-authoring-program/stage5-finalsync.json`。独立源码包、运行包及 S4→S5→S4→S5 启停/回滚检查完成后才提交；Windows 一次不可复现的目录 rename 拒绝作为失败证据保留，不覆盖。根 `.gitattributes` 固定四组发布契约和三份 Blender profile 的 LF 字节，保护声明摘要。

## 未完成与下一阶段边界

- 真实 CARLA 世界加载、Actor 生成、位姿/速度回读和安全清理未验；需阶段 7 GPU 真机脚本。
- XOSC 1.0 正式导出与 esmini 真执行未验；旧 `pipeline.py` 仍是兼容路径，不能作为正式导出结论。阶段 6 必须新建版本化导出契约，不能沿用旧投影丢失时长、角度、路线和行为。
- 未测集群硬件指标；`productionAccepted` 保持 `false`。

2026-12-23合并说明：保留本报告历史。新增完整编辑、精确版本恢复、标准制作包与真实esmini证据、模型可见性和身份会话详见[实际模型报告](model-visibility-2026-12-23.md)、[完整编辑收敛](stage5-convergence.md)、[标准制作续作](stage6-authoring-standard.md)。并行历史阶段报告不自动提升CARLA/生产门禁。
