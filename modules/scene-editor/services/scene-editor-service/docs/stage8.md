# 阶段 8：场景模块产品化交付（软件收敛）

本阶段完成独立场景编辑模块的交付说明和静态审计。没有修改业务 API、场景库、Run、租约、动力学、云控或 CARLA 运行接线。engineVerified=false，productionAccepted=false。

## 交付项

- 独立 README 已覆盖源码安装、8010 本机监听、反向代理身份、Windows/Linux/Docker 启动、健康检查、打包、SHA 校验、版本切换和回滚。
- 新增 docs/user-guide.md，给出道路、资产、编排、保存读回、离线导出和 GPU 真机验证的输入/输出/真实性边界。
- 页面已有真实双服务链和中文组件证据；本阶段静态扫描记录可见中文操作文案审计范围，不把源码标识和协议字段当作页面残留。
- tools/editor.py 仍是唯一源码/运行包入口，包内固定 MANIFEST、锁依赖和校验工具；S4→S5→S4→S5 独立切换/回滚证据沿用阶段 5 包检查。

## 证据

| 检查 | 结果 | 证据 |
| --- | --- | --- |
| Web | 201 passed，类型检查/构建通过 | stage5-final-web.txt、stage5-final-build.txt |
| API | 256 passed，2 个既有依赖弃用警告 | 阶段 7 全量 pytest |
| 独立包/回滚 | passed，四次版本切换、0 平台写入 | pkg-s5-261222T023126/evidence.json |
| 中文页面静态审计 | 通过，英文命中仅源码标识/协议/注释/错误类型 | evidence/stage8-ui-audit.json |
| CARLA | 未验 | stage7.md；需用户 GPU/CARLA 窗口执行 carla_import_verify.py |

## 未完成

真实 CARLA 世界加载、Actor 生成与位姿/速度回读、失败清理实测、ScenarioRunner 复读、集群硬指标和生产签收仍未完成。阶段 8 完成不改变 productionAccepted=false。
