# 阶段一前端交付

状态：本页保留删除前的分步软件验证记录；最新用户授权为直接删除废弃页面，最终范围及后续验证以[页面删除报告](page-removal.md)为准。普通用户现场页面和同种子Run仍未验收，`productionAccepted=false`。

## 实现范围

- 六中心导航骨架按场景资产、被测对象、编排运行、云控协同、测评质量闭环、平台治理组织已有入口。只有场景资产业务在本阶段迁移；其他中心仍使用原实现。项目和测试计划归编排运行，云控及服务说明归云控协同。
- 新 `scene-assets` 模块拥有公共只读目录 API、合同、模型、统一页面和模块测试/部署入口。元数据与资源管理通过所有者公开 API facade 调用原写接口，不直读写其内部存储。
- 单一列表按来源和类型筛选、当前页搜索、服务端分页；按来源、原件和精确版本读详情。版本缺失、重复身份、错误来源、资格抬升和迟到响应阻断；不会用当前版本替换缺失历史版本。
- 详情提供固定来源的制作动作。场景使用 `scenarioId/versionId`，资产使用独立编辑器真实的 `assetId/version`；道路、资产和建模入口通过固定页面白名单及原 SSO 授权链跳转。
- 任务入口明确要求手动配置并核对版本，当前工作站不会自动绑定该目录所选版本。配置、冻结和 Run 的既有边界不变。
- 旧场景/资源整页及管理子路由已删除，所需元数据/资源动作迁入当前中心详情与居中登记弹层，不再保留 `legacyEntry` 提示或旧页重定向。搜索按来源和原件打开精确档案。
- 旧工作站/运行控制/闭环页壳与独立编辑器legacy页已删除。当前Dashboard承接运行控制；独立compose继续制作。共享视口、store和模型仍保留。原写 API 继续兼容，不标记废弃。
- 详情提供键盘焦点循环、Esc 关闭和原行焦点恢复。页面靠玻璃底色、留白和字体建立层次，不使用卡片墙或边框线；保留键盘焦点轮廓。

## 删除前的历史验证

| 命令 | 结果 |
| --- | --- |
| `npm test -- --run src/modules/scene-assets src/app/router.test.ts src/app/scene-editor-redirect.test.ts src/modules/scenarios/views/scenario-page.test.ts --maxWorkers=1` | 初版 6 文件 39/39 通过 |
| `node apps/sim-workstation/src/modules/scene-assets/tests/run.mjs --maxWorkers=1` | 补充真实 SSO 跳转链及焦点测试后 5 文件 38/38 通过；此命令不含独立的场景管理页 3 项，勿累加重叠结果 |
| `npm test -- --run src/app/router.test.ts src/modules/scene-assets/views/catalog.test.ts --maxWorkers=1` | 六中心导航更新后 2 文件 24/24 通过 |
| 同一命令，补明确废弃提示后复验 | 2 文件 27/27 通过（路由 15、页面 12）；最终类型检查、49 文件边界检查及 `git diff --check` 均通过 |
| `npx vue-tsc --noEmit` | 最终页面、SSO 和模块元数据阶段通过；之后导航文字及分组更改由主任务最终类型/构建验证覆盖 |
| `node apps/sim-workstation/src/modules/scene-assets/deploy/entry.mjs check` | 模块归属及宿主声明检查通过 |
| `.venv312/Scripts/python.exe tools/check_center_boundaries.py --json` | 补元数据后 49 文件检查通过，errors 和 outsideStage1Scope 均为空；最终报告由主任务复验 |
| `git diff --check` | 通过；仅已有 CRLF 转换提示 |

首次新增编辑器页面测试曾因原跳转器固定 `/compose` 失败，修复白名单后通过。首次类型检查发现测试代码的选择器元素缺少 `HTMLSelectElement` 转型，修复后通过。未删除或放宽断言制造通过。

废弃提示补测首次发现关闭提示会触发第二次目录读取。将路由监听改为独立业务字段监听后，关闭不重复读取、原件选择和详情保持的原断言通过。

## 用户追加删除授权

用户明确“把废弃得页面直接删除掉”，已覆盖此前兼容期要求。旧页面地址返回未找到，不再保留重定向壳；原业务API、数据和版本保持。算法功能仍从 `/algorithms` 进入。主平台删除15条旧路由，独立编辑器删除2条旧路由；9份废弃Vue页面、1份专属跳转器和5份旧测试文件已移除。测试行为迁入新中心、当前运行页及所有者组件，详见[删除映射](page-removal.md)。

## 边界与未验证项

当前目录仅覆盖制作场景、官方原生考题、资源档案、Actor 模型资产四种来源。道路文件只提供制作入口，尚未进入统一目录；旧 `model-studio` 未纳入目录，未合并其身份与独立建模服务数据。不得据此宣称全量资产生产闭环完成。

目录可读、精确版本可解析不授予执行资格。引擎审核、禁止 GT 输入、安全评价和正式冻结门禁仍由原模块负责。构建由主任务统一执行；真实普通用户、SSO 现场、管理服务新接口和 CARLA 原生生效验收不属于上述软件测试结论。
