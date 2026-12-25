# `aw-hil.scene-export/1`

主平台场景库是唯一权威源；导出服务不保存第二份场景库。离线结构或XSD通过不表示CARLA已加载，也不表示外部工具已运行。

## 请求

```json
{
  "scenarioId": "scenario-id",
  "scenarioVersionId": "version-id",
  "options": {}
}
```

HTTP只接受上述引用，其他字段整单拒绝，旧`/scene-pipeline/export-xosc`也使用同一边界。缺身份401，错版/错摘要/未审核资产拒绝。功能阶段按既有平台身份转发契约调用；客户端自报身份不构成受信认证，生产部署在最后阶段单独验收。

服务端只读`/scenarios/{id}/versions/{versionId}`并校验身份、文档封套SHA与投影；按Actor精确版本读取资产，复算实际GLB及制作包摘要，验证坐标；动力学绑定从平台精确版本解析并核对配置SHA。道路原件限定2MiB，核对摘要及完整道路/材料引用；内置地图仅登记的Town01/03/05。

车辆标准目录来自ActorAsset可选`openScenario`字段（明确来源、性能、前后轴），其他参与者质量来自既有physics。环境标准目录来自Environment可选`openScenario`（来源、真实日期时间、太阳方位/高度/照度lux、能见度）；缺目录拒绝导出，不猜默认值。新增字段为加法兼容，旧记录不自动补齐。

请求正文采用流式计数，导出4MiB、导入ZIP8MiB，总接收期限15秒；拒重复JSON键、非有限数、非法UTF8。超限停止消费后续分块，不先全量缓存。

## 输出与门禁

`POST /api/v1/scene-export/validate`、`/bundle`和`/esmini`均使用同一权威引用。ZIP包含`scene.xosc`、自定义道路（如有）和`manifest.json`。清单闭包包括源场景/版本/快照及文档SHA、坐标变换、资产版本/原件/审核坐标/制作包、动力学引用及配置SHA、生成器版本、分级校验及成员SHA。清单自身不作自引用哈希；哈希用于一致性，不是签名或运行证明。

初速用SpeedAction、路线用AssignRouteAction，支持变速/停车与时间/速度/距离触发；不支持动作定位到具体Actor/动作并整单拒绝。航向只在写WorldPosition时度转弧度；时长必须有限正值。结构、完整XSD、esmini、ScenarioRunner四级分别标明；结构/XSD失败不产生成功下载，未安装/未运行的外部工具为未验。

只实现已验证的 1.0 子集。未有确定映射的跟车、切入、横穿、逆行、闯红灯等动作返回 `unsupported_behavior`，不静默丢弃。XML 解析禁止 DTD、实体和网络；路径禁止绝对路径、父目录、协议和反斜杠。`ESMINI_BIN` 未配置时 `/esmini` 返回 `not-configured` 且 `passed=null`，不计通过。该契约不调用 ScenarioRunner 或 CARLA。
