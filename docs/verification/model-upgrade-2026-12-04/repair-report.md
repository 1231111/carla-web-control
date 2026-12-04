# 行人检测模型优化交付

日期：2026-12-04。范围：总规格V1.1.2 §44；用户要求按照模型升级、场景微调和阈值校准建议实施。本轮完成官方S模型接入、独立真实推理/回归与训练数据门禁；没有数据/训练框架时不伪造微调。当前原API进程未加载本次代码，页面仍是Nano，不把离线改善当现场已生效。

## 已完成与验证结果

1. 下载并固定官方YOLOX-S/640 ONNX：35,858,002字节，SHA256 `c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063`。沿用Megvii Apache2许可证，官方来源/实际输出/原始decode证据保留。Nano416基线仍可显式选择。
2. 同图、相同35%门槛、无额外裁剪/真值输入：完整2560×1440的车前行人由Nano候选7.295%未发布，提升为S640约64.936%并发布正确位置行人框；用户局部截图由约20.026%到77.672%。四张开发图每模型2次暖机+5次采样，完整检测列表与原图SHA在model-comparison.json；不是独立精度/召回评测。
3. 有限CPU线程实测：S整图单线程中位1074.8ms，2线程419.4ms，4线程263.7ms/P95 284.0ms；另一原始图4线程179.7ms/P95 193.6ms。4线程检出框/分数相同。使用现有CPU provider、inter-op1、sequential；线程限制1–4，不安装GPU依赖、不占满所有CPU。不宣称5Hz或端到端低延迟已达标。
4. 新源代码bootstrap默认`AISTAR_CAMERA_MODEL=yolox_s`和`AISTAR_CAMERA_INTRA_THREADS=4`；明确Nano选择及缺权重/错hash失败，不静默fallback。父进程/子进程分别验证hash，握手核验模型名/ID/尺寸/output/预处理/raw decode/provider/阈值/线程，快照及配套图片头不再硬编码Nano。
5. 独立真实S推理子进程完成完整原图输入、同帧2560×1440 JPEG输出、实际行人检出、source/generation/旧结果拒收及真实子进程退出；原Nano队列、生命周期、同帧缓存、自车过滤保person等回归保持。没有启动第二个业务服务或接管真实传感器。
6. 微调数据工具准备完成：审核来源、COCO图像/bbox/类别校验，按scene/sequence隔离train/val/test，跨集合重复图片SHA拒绝，person正/负样本统计，1/8类head与现85维接口不兼容提示。模板默认pending，不能冒充数据已就绪。

## 测试与构建

| 检查 | 本轮结果 |
|---|---|
| 聚焦：profiles、原camera、自车排除、数据门禁 | 53/53通过 |
| backend全部20个测试模块 | 243/243通过，38.222秒；backend-tests.log |
| Vue live-engine数据/图像/来源/组件回归 | 55/55通过；frontend-tests.json |
| Python编译检查 | bootstrap及修改的模型/worker/CLI/数据工具均通过；python-compile.json |
| Vue类型与生产构建 | vue-tsc通过；Vite20.60秒通过，保留既有大chunk警告；build.log |
| 保存图像CLI | `verify_image.py --model yolox_s --threads 4`实际通过，原尺寸完整图person .649359+car .940072；cli-s640/inference.json |
| 当前真实接口GET观察 | 引擎仍连接、Town10HD_Opt/ego34/camera42保持；实际model仍Nano及原hash；live-status-after.json |

原始图与S预览已人工目检：front_person_original-s640.jpg中的行人框对应车前人物，未把左侧另一候选误当该目标。预览顶部标明离线实测、不代表精度/现场验收；真实像素保留原场景车牌。其它帧未完整标注，不能以少量输出声称所有其它类别无回退或无误报。

## 新增/修改文件

- `backend/infrastructure/perception/model_profiles.py`：不可变可信Nano/S配置及元数据、有限线程。
- `models/yolox_s.onnx`：官方模型原字节。
- `camera_detector.py`、`camera_worker.py`、`yolox.py`：所选模型/完整性与几何检查、握手/真实元数据、可控线程；保留独立进程及最新帧管线。
- `download_model.py`、`verify_image.py`：明确profile下载/同图CLI，hash/大小/原子替换，失败不覆盖现有文件。
- `backend/bootstrap.py`：仅真实detector初始化使用S+4默认；其它世界生命周期不修改。
- `backend/test_detector_model_profiles.py`：10项配置/错误/握手/下载和真实S进程回归；原测试未删除或放宽。
- `training/validate_dataset.py`、`manifest.template.json`、`backend/test_training_dataset.py`：轻量数据门禁及9项临时fixture测试。
- 规格、README、模型卡及三份追踪文档；本目录comparison/threads/training/测试和状态证据。无新框架、依赖、业务模型或后端API。

## 复现命令

在仓库根目录执行（都读取保存图像/文件，不控制真实世界）：

```powershell
& '.\.venv312\Scripts\python.exe' backend/infrastructure/perception/download_model.py --model yolox_s
& '.\.venv312\Scripts\python.exe' backend/infrastructure/perception/verify_image.py --model yolox_s --threads 4 --input docs/verification/pedestrian-detection-2026-12-04/live-input.jpg --output docs/verification/model-upgrade-2026-12-04/cli-s640
& '.\.venv312\Scripts\python.exe' -m unittest backend.test_detector_model_profiles backend.test_camera_detection backend.test_ego_exclusion backend.test_training_dataset -v
```

单线程/有限线程完整对照脚本和逐次数据见model-comparison.md。数据门禁精确命令及模板说明见training-readiness.md；当前没有真实数据集，该命令不能写成已验收通过。

## 未完成项与上线门禁

- **当前页面未生效。** 旧8001没有正式模型切换/重载接口；此前业务进程重载已被自动安全审查拒绝（blocked by policy，未提供具体原因）。本轮未重试或改工具绕过，也未强杀worker、关闭/重建相机或替换Nano文件逃过校验。源码默认S不等于当前进程已加载；实际GET仍报告Nano。需要在允许的正式维护部署流程加载此版本并再验收。
- **尚未微调。** 当前没有审核COCO标注/train-val-test划分、训练checkpoint或PyTorch/torchvision环境；只有ONNXRuntime，不能凭几张截图训练并宣称泛化。未安装新训练框架或用模型预测当标签。正式训练/导出仍待这些资源齐备，详细缺项在training-readiness.md。
- **尚未校准阈值。** 继续35%基线；独立验证集未齐备，不为单图降门槛，不把预测分数当准确率。需要独立场景的行人召回/误报、车辆/灯等已有类回退、首次检出延迟及真实流水线P95/长期负载验证。
- **实时性能尚未达标。** 4线程是当前离线纯推理改善，正例中位263.7ms已超过5Hz的200ms周期，还不含其它阶段。原相机配置/画质/Hz未降低；实际处理Hz必须实报，不能改过期时间掩盖变慢。若5Hz为硬门禁，需要另行验证GPU provider/负载或其它模型方案后决定，不在本轮冒称完成。
- 既有后台部署未生效项、自车排除、近距低Hz、管理任务绑定及P19/P21/招标其它未完成项不因本轮模型接入自动通过。

本轮已完成可运行代码/可信模型/独立推理与回归交付；现场加载、真实数据微调及整体精度/实时性验收明确保留，不宣称全部优化已上线。
