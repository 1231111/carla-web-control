# 一级模块收拢报告

> 历史记录：用户已明确纠正，独立服务源码应放在所属功能模块内，最新结果见[本轮报告](module-contained-services.md)。

> 历史记录：当前源码已按用户最新要求归属独立部署进程，见[进程整理报告](process-ownership.md)。本页目录是前一轮结果。

阶段/任务：V1.2.80 §78.33，按用户纠正收拢根模块，并保留数据存储一级模块。

## 结果

根 `modules/` 从 17 个平级目录收为 6 个目录，其中 5 个是功能模块，`_shared` 是公共技术支持：

```text
modules/
  platform/             # 测试管理平台
    modules/            # 项目、任务、测评、资源、场景库、需求、系统等9个子模块
  simulation/           # 仿真运行时
    modules/            # 实时引擎、工作站桥接
  data_storage/         # 数据存储
    modules/            # 数据中心、归档读回、回放
  algorithm_center/     # 算法中心
  scene-editor/         # 独立场景制作
  _shared/              # 公共技术支持
```

13 个小业务目录已真实移入所属一级包，没有在根目录保留同名占位或兼容文件夹。一级包提供 API 装配、契约索引、测试与部署入口；子模块仍维护原有五类代码。当前机器可读清单见 [module-inventory.json](module-inventory.json)。

数据存储包含 `data_center` 与 `replay` 两个内部子模块。采集、只读回放、复制和长期归档继续是原有独立服务；`data_storage/module.json.deploymentTargets` 明确对应 `platform-api`、`ingest`、`replay`、`replicate`、`archive`。打包入口必须选择一个角色，不新增合并进程或集中启动。见 [数据存储说明](../../../modules/data_storage/README.md)。

## 修改范围与兼容

| 修改 | 验证范围 |
| --- | --- |
| 13 子模块物理路径、绝对导入、端口映射和旧 `app`/测试委托 | 编译、71 个同对象别名及双向 patch、场景/回放/资产 HTTP、工作站与独立入口 |
| 一级 API 聚合与宿主装配 | 155 个 API 路径和全部 Schema 与原入口逐项比较，资源监控路由顺序保留 |
| 深层测试/部署脚本 | 以源码或自身扁平运行包锚点定位，不依赖固定 parents 层数；一级入口递归发现子模块测试 |
| 平台发行清单及打包器 | 根包标记与明确声明的嵌套 `module.json`；测试、数据、父路径、未准入 JSON 继续拒绝；八角色仓库外导入 |
| 场景契约发布 | 目标改新平台路径，发布快照检查通过；运行时五份快照字节未变 |
| 模块边界检查 | 递归扫描，按最近模块清单识别归属；绝对和相对跨子模块私有导入都拒绝 |
| 数据存储发布入口 | `ingest`、`archive` 两个明确角色经新入口实际打包，ZIP 身份及完整性通过 |

未改变页面、前端源码目录、HTTP/WS、权限、状态机、业务数据格式或现场服务。默认场景/管理/数据中心/回放目录与原测评 `app/data/evaluations` 差异均保留；Blender 工具目录不漂移。没有迁移现场数据、重启服务或切换 CARLA 世界。

逐文件归属继续见 [backend-file-map.json](backend-file-map.json) 和 [backend-test-map.json](backend-test-map.json)。旧报告/测试证据保持历史内容，当前结构以本报告为准。

## 实际验证

- 最终六目录版 HTTP/持久化/入口/契约/工作站：**43 项、21 子断言通过**。
- 公开 API/宿主装配/算法：**26 项、4 子断言通过**。
- **71/71** 旧导入保持同对象，6 个存储/工具路径保持原值。
- 完整 OpenAPI：**155 个路径、全部请求/响应 Schema 完全一致**。
- 平台、仿真、数据存储递归发现测试模块 **42/24/7**；嵌套资源测试 5 项通过，数据存储/数据中心/回放隔离导入通过。
- 发布清单、嵌套准入负例、仓库外导入、深层边界与一级清单：**15 项、689 子断言通过**。
- 新数据存储入口实际打包 `ingest`、`archive` 通过；Python 编译、场景契约发布检查、模块边界检查和 `git diff --check` 通过。

证据：[consolidation-verification.json](consolidation-verification.json)、[发布与边界](evidence/consolidation/release-final.txt)、[存储入口](evidence/consolidation/storage-package-entries.json)。测试组存在交叉，不相加宣称独立总数。中间五目录版日志保留；最终结果均使用 `final-*` 或明确的六目录证据。

本轮未修改前端源码，依用户定向测试规则不重复其类型检查和构建；Python 后端以编译和实际发行包构建/仓库外导入验证。没有重跑上轮已确认的旧失败全量。平台既有失败、CARLA 内容包/原生 Actor/正式 Run 及生产门禁继续保留，本次不宣称整个平台验收通过。

是否符合本轮收拢规格：是。完成后停止，不自动部署现场。

## 当前入口

```powershell
python tools/verify_module_boundaries.py
python modules/platform/deploy/check.py --list-tests
python modules/platform/modules/projects/deploy/check.py --test
python modules/data_storage/deploy/check.py --import
python modules/data_storage/deploy/package.py archive --output release/archive-service.zip
```
