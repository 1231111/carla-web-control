# 阶段6精确版本导出与离线验证前端

实现范围仅包括 `SceneComposer.vue`、`exportClient.ts`、`SceneExportDialog.vue`及对应测试。后端导出契约、唯一场景库、ScenarioRunner旁路和CARLA世界写者未改。

## 行为

- “发布不可变版本”只对已保存、已读回、非历史草稿显示可用，复用 `publishComposerDocument` 的CAS和独立读回；发布不启动仿真、不代表模型或生产验收。
- “导出与验证”只从主平台列出不可变版本。请求只发送 `scenarioId`、`scenarioVersionId` 和空 `options`，绝不发送当前客户端文档、资产目录或客户端生成时间。
- 未保存编辑显示明确提示，导出只包含选择的已保存版本。历史版本可读和导出，但不能发布或覆盖。
- 结构、完整XSD、离线播放器和 ScenarioRunner/CARLA 分层展示；HTTP 200、总 `passed`、进程退出或自动报告都不能替代分层结果。

## 客户端安全边界

`exportClient.ts` 固定15秒总时限、有限流式响应和固定同源路径。校验结果保存XOSC SHA；下载要求响应类型、附件、契约和XOSC SHA一致，并逐成员验证固定 `scene.xosc`、`road.xodr`、`manifest.json` ZIP 的目录、CRC、长度、路径、重叠、尾随数据和清单 SHA。清单必须绑定所选版本且 `engineVerified=false/productionAccepted=false`。

离线作业复用既有有界 `authoringWriteState`。提交拿到作业编号后只查询同一固定URL并核对输入SHA；没有编号的未知提交不能重发、换版或通过关闭重开解除。取消最多请求一次，`cancelRequested` 不代表清理结束，只有终止状态且 `cleanupConfirmed=true` 才解锁。成功还必须包含XOSC/道路摘要、CSV/记录摘要、有界帧和时长复验以及 `routeTrackingVerified/nativeAssetsVerified/physicalAccuracyVerified=false`。

父级离开守卫、beforeunload、打开/新建/另存/发布按钮均接收导出 pending/unknown 状态。弹窗含初始聚焦、Tab 围栏（含 summary）、Esc 处理和卸载恢复焦点。父场景身份变化时，未决作业继续绑定原场景/版本，禁止将旧版本目录套入新场景；普通身份变化在无未决作业时清空并重读版本目录。

## 验证

`exportClient.test.ts` 43 项覆盖引用限制、分层校验、固定URL、输入SHA、作业状态、未知提交、取消、成功产物证据、ZIP/CRC/路径/长度/响应头和停滞流。

`sceneExportComponent.test.ts` 16 项覆盖无默认版本、未保存提示、空版本、历史预选、焦点/Tab、pending/unknown父子导航、无jobId锁、场景身份变化、轮询、迟到点击、发布确认和历史只读。

与既有 `sceneComponents.test.ts`、`sceneDocumentApi.test.ts` 合计 113 项通过，日志见 [export-ui-final.txt](evidence/production-completion/stage6/export-ui-final.txt)。`npm run typecheck` 和 `git diff --check` 通过。

权威后端已将不可变版本 `createdAt` 转换为固定 UTC `generatedAt`，使 `/validate`、`/bundle`、旧URL读回和 `/esmini` 的 XOSC 字节/摘要稳定；前端仍保留严格 SHA 门禁。后端跨路由149项证据见 `evidence/production-completion/stage6/export-identity-api-first.txt`。

未完成项：真实离线工具/CARLA/ScenarioRunner及生产受信身份仍未验；未配置工具或清理未知继续显示为未通过，不冒充真实运行能力。 
