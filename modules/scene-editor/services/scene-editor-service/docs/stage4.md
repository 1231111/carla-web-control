# 阶段 4：Blender 无头资产流水线

> 下文为早期不合格实现与历史记录，不能据此操作现行接口或认定通过。旧三份报告的碰撞/分件/FBX/登记缺口已在同阶段收敛，旧证据保留。现行HTTP只接收GLB/FBX字节，完整包随平台资产版本留存；最终结论、测试与边界见[阶段4收敛报告](stage4-convergence.md)。制作候选仍不等于CARLA蓝图或生产验收通过。

## 实现

新增独立 Blender 4.5.18 LTS 无头边界。`SCENE_EDITOR_BLENDER` 未配置时返回 501；工具以 `--factory-startup --disable-autoexec --python-exit-code 1` 启动，来源、输出、报告和摘要均显式记录。仅接受 GLB 或 Blender 工程文件，导出为 CARLA 候选 GLB 并生成可审计碰撞候选、网格数量、材质和 Blender 版本报告。候选文件放在外部临时目录，不进入 Git。

车辆检查四轮、左右车门、前盖和后舱盖分件。行人检查至少 163 根骨骼以及网格的骨骼蒙皮修改器。交通灯检查红/黄/绿材质独立存在。缺件、缺骨骼、缺蒙皮和缺材质都会失败，流水线没有空物体补齐逻辑。碰撞是明确标注的 Blender 包围盒候选，不能被当作已经在 CARLA 生效的碰撞体。

## 实际小样证据

使用仓库外已核验的来源实跑 Blender 4.5.18：

- CarConcept CC BY 4.0，源 SHA `c272098089d78c5cd9fd9f24ff50ee8acf8d932c55f2d55fc10adb6c8998966b`，导出 SHA `48942b300cc45e638788520acc509969b1daea419d32b95cbfe5dcfaf3d2d781`，98 个网格/29 个材质，四轮和车身分件检查通过。
- MakeHuman CC0 study.blend，源 SHA `f5fa9224fcb9d735f1918c7f82165da1acf19dcf4c5fc737f93c243103adba18`，导出 SHA `0f11a65aadc0b296ac60aed34c2d60c1197bc32f97095bacecf0af7044c65378`，7 个网格/真实蒙皮工程通过。
- Signalrenders EOI CC BY 4.0，源 SHA `a86d844e21f31c67bfcccf8d3d7d42d7dd2c35d903f093ce33e473c312cbb592`，导出 SHA `e472de3ffba8c4c0c22e36a3b9d3f265c309725072e9105a1517821077bf9cf4`，35 个网格，六个三色 ON/OFF 材质存在。

逐项来源、作者、许可和使用限制见仓库外 `C:/Users/abc/.codex/scene-authoring-program/tools/study/license-provenance.json`，本阶段没有把研究目录复制进仓库。报告原文在 `evidence/stage4-{car,pedestrian,signal}.json`，三份摘要见 `evidence/stage4-sha256.json`。

## 登记接线与门禁

`register_candidate` 提供候选 GLB 到独立资产网关的两步登记接线：先上传字节并核对 `storageVerified`/SHA，再提交 ActorAsset 契约并核对读回摘要。缺少可信身份、上传拒绝、登记拒绝或摘要不一致都会失败且不会自动重试。由于当前没有运行中的认证主平台，本阶段只验证了无身份拒绝，未把本机候选资产写入平台资源表。

## 门禁和边界

缺 Blender 和缺输入各有明确失败测试。三份真实小样已在本机外部 Blender 实体上运行。阶段 4 还没有把导出物提交资产登记接口，没有验证 CARLA 导入、蓝图生成、Actor 位姿回读、动画控制或传感器碰撞；因此不能把导出候选称为可运行 CARLA 资产。productionAccepted=false。
