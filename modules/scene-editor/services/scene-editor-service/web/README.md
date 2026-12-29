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

根路径保留场景编号、精确版本、查询参数与锚点进入 `/compose` 编排页；`/pipeline` 展示网关报告的状态。废弃的 `/workstation` 反向入口和 `/canvas-legacy` 画布已删除，这两个地址返回页面不存在。

请勿在 `VITE_*` 配置或链接中放置密钥。生产部署仅为已注册制作页面提供静态页回退，并将场景 API 交给网关处理，避免将 API 错误改写为页面内容。
