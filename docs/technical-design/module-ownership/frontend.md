# 前端模块所有权重构

用户授权每个模块自己包含 API、业务代码、契约、测试和部署入口。本次保持既有 19 个前端模块、Vue 平台宿主、路由、HTTP 地址、身份权限、时限和业务行为，未新增服务或依赖。

## 已落地结构

每个 `apps/sim-workstation/src/modules/<name>/` 具有以下自有入口，`module.json` 可由仓库检查器扫描：

| 内容 | 入口及所有权 |
| --- | --- |
| API | `api/client.ts` 持有本模块的既有端点实现；`api/index.ts` 声明本模块业务实际消费的依赖模块客户端 |
| 业务 | 既有 `stores/`、`models/`、`services/`、`components/`、`runtime/`、`views/` 等保留在模块内 |
| 契约 | `contracts/types.ts` 持有从集中 API 迁出的本模块 DTO；`contracts/index.ts` 是模块公开入口 |
| 测试 | `tests/run.mjs` 运行模块内已有业务测试，测试断言与夹具仍与业务代码相邻 |
| 部署 | `deploy/entry.mjs` 提供 `check`、`test`、`typecheck`、`build --outDir ...`，`deploy/README.md` 说明现有宿主共部署方式 |

实际从 `src/api.ts` 移出 **123 个端点实现、94 个 DTO 声明**。逐个比较 TypeScript AST 中端点属性正文，123 个实现正文全部保持原样。根 `api.ts` 从 62,115 字节降至约 2 KiB，只保留兼容导入、机械组合和类型再导出。模块业务代码不再导入根集中 API。模块明细及依赖见 [验证记录](frontend-verification.json)。

`shared/http/index.ts` 仅持有 HTTP 信封、请求/有界请求、错误类型、既有 actor/Bearer 身份衔接和无领域逻辑的兼容对象组合。既有根入口与模块入口共享同一对象，原有 `vi.spyOn(api, method)` 在任一入口替换时都能被另一入口观察。原集中 API 的 `vi.mock` 测试适配为共享传输组合接缝，断言、业务夹具和预期未改。新增两项测试专门验证双向 spy 兼容。

模块之间继续显式复用既有契约和业务能力。例如报告是测评页的既有组合入口，不复制测评实现或新增报告 HTTP 契约；其测试入口实际运行原有报告加载、错误反馈与导出测试。没有自有 wire payload 的组合模块用空导出明确表达，不制造新领域模型。

## 验证与改动对应

| 改动 | 实际验证 |
| --- | --- |
| 共享 HTTP、根兼容入口、123 个端点迁移与调用导入调整 | 静态引用闭包选取 90 个测试文件，978 项通过、0 失败；覆盖 API 错误/认证、导航、所有受影响业务 store/页面及仿真使用方 |
| 根 API 与模块 API 的共享对象语义 | `src/shared/http/module-api.test.ts` 2 项通过 |
| 模块 manifest、测试/部署入口 | 19 个 `deploy/entry.mjs check` 实跑通过；projects 模块测试入口 9 项通过；reports 模块入口 14 项通过 |
| 模块 DTO 与跨模块类型引用 | `vue-tsc --noEmit` 通过 |
| 现有宿主发布制品 | 通过模块入口执行类型检查与 Vite 构建，输出 `.module-builds/module-ownership-20261224/`；保留现有 `dist` |

受影响测试文件清单见 [frontend-affected-tests.json](frontend-affected-tests.json)。本轮改变共享请求与全部领域 DTO 的源码归属，因此按用户测试规则扩展到实际引用闭包；未运行无关联的独立场景编辑器或后端测试。

构建仍提示既有 `factory-panorama.jpg` 在运行时解析及部分 chunk 大于 500 KiB；未据此引入布局、依赖或分包变更。部署入口构建只允许 `.module-builds/` 下尚不存在的新目录，避免覆盖现场制品。

## 使用与边界

在仓库根目录运行示例：

```powershell
node apps/sim-workstation/src/modules/projects/deploy/entry.mjs check
node apps/sim-workstation/src/modules/projects/tests/run.mjs
node apps/sim-workstation/src/modules/projects/deploy/entry.mjs typecheck
node apps/sim-workstation/src/modules/projects/deploy/entry.mjs build --outDir .module-builds/projects-review
```

前端 19 个模块继续随现有平台站点共部署。模块入口能独立检查、测试并调用既有宿主构建，不表示各页面被拆成独立 HTTP 服务。没有切换现场进程、修改部署端口或迁移运行数据；CARLA/生产验收状态不由目录重构改变。
