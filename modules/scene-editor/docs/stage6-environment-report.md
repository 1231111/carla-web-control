# 阶段6环境表单子任务

基线`28590ad`，按`stage6-implementation-scope.md`的S6-D01实施。仅修改`web/src/SceneSettingsDialog.vue`，新增`SceneEnvironmentFields.vue`与`sceneEnvironmentFields.test.ts`；模型、API、道路派生流程和其他页面未改。

新纯组件受控编辑既有`environment.openScenario/nativeWeather`。标准环境提供来源、日期时间、云状态、太阳方位/高度/照度、雾能见距离和独立无量纲摩擦缩放；原生环境提供来源、目标CARLA版本、7个基础字段及7个可选字段。启用时字符串/数值均空，不生成日期、太阳、天气或目标版本默认。取消勾选明确清除整段；可选数字清空省略、必填清空为本地null并交原校验拒绝，零值保留。日期使用文本完整保留小数秒，无时区换算。

已有文档按纯克隆保留，不污染原版本或互相推算两类参数。只读/busy同时禁用控件与事件。设置弹窗仅在有高级目录时先调用原`normalizeEnvironment`，不完整/越界/非有限/日期或场景时刻冲突时留在弹窗显示中文字段提示，不发apply、不触发父层道路派生。未启用目录的旧空档案保持原行为，不猜天气/时长。完整提交仍沿原一次场景编辑事务，撤销/重做/快照重开字段一致。新details摘要纳入原Tab焦点围栏。

验证：4个定向文件193 passed（新42项、原sceneDocument104、sceneComponents24、sceneComposer23），0 failed；`vue-tsc --noEmit`通过，`git diff --check`通过。证据：`docs/evidence/production-completion/stage6/environment-web-final.txt`、`environment-typecheck-final.txt`。第一轮1个新增busy按钮文案定位测试已修正，初次类型检查只遇其他并行文件错误，最终均通过。

主代理已独立审查字段覆盖、空启用、纯克隆/清除、日期精度、只读/busy及apply前置，未发现阻断；其中文header建议已采纳。子任务未做真实气象标定或引擎下发/回读，未称参数已生效。整体生产构建、1920/640截图及仓外安装由阶段6主报告归集。
