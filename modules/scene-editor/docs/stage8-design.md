# 阶段 8 设计与预登记：场景模块产品化交付

阶段 5–7 已通过各自软件门禁并推送至 59921da。本阶段只做 modules/scene-editor/ 的交付包装、中文界面静态审计、部署说明、流程说明和可复核证据，不改变 SceneDocument/1、道路/资产/导出/导入契约，不改主平台 Run、租约、动力学、云控或 CARLA 运行代码。

## 范围

- 复核独立源码包和运行包入口、锁依赖、Docker/Windows/Linux 启动命令、健康检查、版本切换和回滚命令。
- 复核场景编辑页面的可见操作文字为中文；TypeScript/Three.js 标识、协议字段、源码注释和错误堆栈不作为可见文案缺陷。
- 新增中文使用说明，以流程图表达“准备道路→登记资产→编排场景→保存读回→离线导出→GPU 真机验证”的输入、输出和真实性边界。
- 记录独立包、S4→S5 回滚、阶段 5–7 测试及 CARLA 未验边界；不将单机观测或离线包验证写成招标性能或生产验收。

## 预登记文件

仅允许新增/修改：README.md、docs/stage8-design.md、docs/stage8.md、docs/user-guide.md、docs/evidence/stage8-ui-audit.json、docs/progress.md、docs/requirements-matrix.md。不新增依赖，不改服务 API 和页面业务逻辑。

## 门禁

- npm run typecheck、npm run build、Web 201 项和 API 256 项保持通过。
- 独立发布/回滚证据引用现有 pkg-s5 通过包；阶段 6/7 只引用离线测试和未接入声明。
- 用户说明和报告必须明确 engineVerified=false、productionAccepted=false，真机 GPU 窗口是阶段 7 的天然停点。
