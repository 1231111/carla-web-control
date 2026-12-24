# 全页面 HTTP 凭证与按变更选择测试

阶段：既有 §78.26 认证链缺陷修复，V1.2.74 §78.27；不新增业务阶段。

## 原因与完成项

- 创建道路弹登录的原因是编排页用 `target="_blank" rel="noopener"` 打开页面，新标签没有当前标签的 sessionStorage token。道路业务 API 本身已在公共 fetch 层注入 Bearer。
- 编排页、兼容标准包、开源工具、车辆创建、资产库和道路创建改为当前标签 SPA 导航，复用当前 token；沿用未保存内容、在途写入及未知结果离开保护。兼容入口正确保留精确场景和版本参数。
- 主站所有同源 HTTP fetch/XHR 使用当前 Bearer；场景模块的同源 fetch（包括原件、模型、纹理）也统一携带当前 audience token。登录/验证/一次性兑换启动端点按既有契约处理，不向外部站点或本地 blob 注入 token。
- 受保护原件下载从原生链接改经 fetch/blob；主站全景和场景道路纹理先认证读取，再由本地 blob 解码。读取/解码有期限，卸载取消并释放资源，401/403 不以其他图片路径绕过。
- 过期的旧请求返回 401 时，不清除已更新的会话。普通当前请求 401 仍进入既有登录失效流程。
- 用户追加测试规则已写入 `AGENTS.md`：按文件与引用关系选择测试类，公共层变更补关联回归，不跑无关全量测试。

## 修改文件

主站：

- `apps/sim-workstation/src/app/platformAuth.ts`、`platform-auth-guard.test.ts`
- `apps/sim-workstation/src/api.ts`
- `apps/sim-workstation/src/modules/live-engine/components/CarlaSceneImportPanel.vue` 及对应测试
- `apps/sim-workstation/src/modules/dashboard/views/VehiclePreview3D.vue`
- `apps/sim-workstation/src/shared/httpTexture.ts` 及对应测试

独立场景模块：

- `modules/scene-editor/web/src/editorIdentity.ts` 及对应测试
- `modules/scene-editor/web/src/editorTexture.ts` 及对应测试
- `modules/scene-editor/web/src/sceneViewport.ts`、`sceneViewportInteraction.test.ts`
- `modules/scene-editor/web/src/SceneComposer.vue`、`SceneRoadPicker.vue`
- `modules/scene-editor/web/src/sceneComponents.test.ts`、`sceneExportComponent.test.ts`

文档：`AGENTS.md`、`PRODUCT_SPEC.md`、本报告、进展、假设及需求追踪。

## 测试选择与结果

| 变更/关联影响 | 对应测试类 | 结果 |
| --- | --- | --- |
| 主站认证请求层、现有 API 错误与身份约束 | platform-auth-guard、platformSessionExpiry、api-error、runAccess | 34 通过 |
| 标准源文件下载入口 | CarlaSceneImportPanel | 7 通过 |
| 主站全景 HTTP/解码/取消/权限失败 | httpTexture | 7 通过 |
| 场景认证与 Bearer/SSO/401 竞态 | editorIdentity | 9 通过 |
| 场景纹理 HTTP/解码/取消/超时/资源释放 | editorTexture | 4 通过 |
| 纹理加载变更关联真实视口控制器 | sceneViewportInteraction | 14 通过 |
| 场景/道路入口与未保存、导出未知结果离开保护 | sceneComponents、sceneExportComponent、sceneLeaveGuard | 52 通过 |

按最终测试类计 **127 项定向测试通过**。只对后续修改的纹理类及其视口依赖补测；未重复无关全量功能测试。两套受影响前端均执行类型检查与生产构建；保留既有大 chunk 警告，主站保留已有 factory-panorama CSS 资源构建时未解析提示。

## 接口与现场范围

未改变服务端 API、业务模型、权限、Redis TTL、CARLA 或 Run 状态机。前端新增下载 helper 仅调用已有原件接口。未重启引擎、网关或平台服务，未创建场景、资产、Run 或身份。

8010 `/compose`、`/roads`、`/assets`、`/tools`、`/compose-standard` 均返回200，HTTP入口与最终本地 dist 逐字一致；入口 `/assets/index-0-5GQrpS.js` 的现场响应字节与构建文件摘要一致。主站 5173 返回200，使用源码开发入口。真实用户浏览器的登录状态及点击链未由本报告代签：当前 CUA 未暴露用户 Chrome 标签；请求头、取消、权限失败与导航行为证据来自上述定向测试。首次文档、脚本/CSS 等公开启动资源保持现有加载方式。`productionAccepted=false`，不代表 CARLA/生产验收。

符合范围：是。交付后按用户审阅，不进入其他功能阶段。
