# 场景编辑独立模块

前端以本目录为安装和构建入口。使用 Node.js 24 和随模块提供的 `../vendor/aw-hil-editor-foundation-1.0.0.tgz`。依赖版本及工具包完整性由 `package-lock.json` 锁定。

保留 Vue 3.4.31 和 Three.js 0.167.1。Pinia 2.1.7 和 Element Plus 2.13.4 与此 Vue 版本兼容。Pinia 2.3.1 要求 Vue 3.5.11 以上，Element Plus 2.13.5 到 2.13.7 引入依赖 Vue 3.5 的 VueUse 12，2.14 系列使用要求 Vue 3.5 的 VueUse 14 或 15。升级时请同时检查 `npm ls --all` 及构建结果。

```sh
npm ci
npm test
npm run build
```

`npm run build` 会先执行 `npm run typecheck`，通过后将前端和本地素材输出到 `dist/`。使用 `npm run dev` 启动开发站（5174），使用 `npm run preview` 预览构建结果（4174）。生产部署见[模块说明](../README.md)。

| 配置项 | 使用范围 |
| --- | --- |
| `VITE_SCENE_EDITOR_SERVICE_URL` | 开发和预览时的场景网关地址，默认 `http://127.0.0.1:8010`。仅转发 `/api/v1/scenarios`、`/api/v1/scene-pipeline`、`/api/v1/scene-editor` 及其子路径。 |
| `VITE_PLATFORM_WEB_URL` | 开发启动或构建时设置为浏览器可访问的主平台 HTTP(S) 地址。只取源地址，不得包含账号密码。变更生产地址需重新构建。 |

根路径打开三维画布，`/pipeline` 展示网关报告的状态。`/workstation` 保留旧版入口，点击链接后访问主平台固定路径 `/scenario-editor/legacy`，保留当前查询参数和锚点。主平台地址缺失或无效时入口显示提示，仍可返回三维画布。链接可用性取决于主平台，旧版页面及其运行控制由主平台提供。

请勿在 `VITE_*` 配置或链接中放置密钥。生产部署需为两个深链接提供静态页回退，并将场景 API 交给网关处理，避免将 API 错误改写为页面内容。
