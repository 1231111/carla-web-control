# `aw-hil.scene-export/1`

这是阶段 6 的离线 OpenSCENARIO 导出契约。主平台场景库仍是唯一数据源；导出服务不保存第二份场景库，也不表示 CARLA 已加载。

## 请求

```json
{
  "scenarioId": "scenario-id",
  "scenarioVersionId": "version-id",
  "document": "SceneDocument/1 JSON",
  "documentSha256": "小写 SHA-256",
  "assets": {"actor-id": "该 Actor 的精确版本导出目录"},
  "road": {"source": "opendrive|carla-map", "fileSha256": "...", "path": "road.xodr"},
  "roadBytes": "OpenDRIVE 原件的十六进制字节"
}
```

`documentSha256` 必须是规范 JSON 的摘要。OpenDRIVE 原件必须逐字节匹配 `road.fileSha256`，大小限定 2 MiB；内置地图只允许已登记的 Town01、Town03、Town05。每个 Actor 必须提供尺寸；车辆还必须提供性能、前后轴和轴距；行人/障碍物必须提供质量。缺字段禁止猜默认值。

## 输出与门禁

`POST /api/v1/scene-export/validate` 返回规范导出摘要和结构门禁；`POST /bundle` 返回包含 `scene.xosc`、自定义道路原件（如有）和 `manifest.json` 的 ZIP。清单记录场景/版本/文档/道路/资产身份和每个成员摘要。航向只在生成 `WorldPosition.h` 时由度转弧度一次；时长直接写入 `SimulationTimeCondition`。

只实现已验证的 1.0 子集。未有确定映射的跟车、切入、横穿、逆行、闯红灯等动作返回 `unsupported_behavior`，不静默丢弃。XML 解析禁止 DTD、实体和网络；路径禁止绝对路径、父目录、协议和反斜杠。`ESMINI_BIN` 未配置时 `/esmini` 返回 `not-configured` 且 `passed=null`，不计通过。该契约不调用 ScenarioRunner 或 CARLA。
