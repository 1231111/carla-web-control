# 显式 CAN 映射合同

`transport.kind=can` 仍用同一 HIL 服务/设备生命周期。`channel`、`interface`、`bitrate` 由部署方指定；新增可选 `encoding`，缺失时明确blocked。只有配置CAN时才加载可选 `python-can`，没有该库或真实接口时blocked；不加入强制依赖，不猜厂商DBC或自动生成安全信号。接口实现为 `infrastructure/can_transport.py` 的 `MappedCanDevice`，现有 `CanDevice` 委托它。原 Ethernet 协议与signal-map v1保持。

encoding为完整 `aw-hil.hil-can-map/1`：

```text
{
 contractVersion, version（与注册signal-map版本相同）, fd:boolean,
 messages:[{
   name, canId:int, isExtended:boolean, dlc:payloadBytes,
   direction:"tx"|"rx", operations:["check"|"frame"|"emergency-stop"],
   signals:[{
     path, bitOffset, bitWidth, byteOrder:"little"|"big", signed:boolean,
     scale, offset, unit, codec:"number"|"utf8", textOffset, textBytes
   }]
 }]
}
```

`dlc` 表示实际载荷字节数：经典CAN为1..8，CAN-FD按1..8/12/16/20/24/32/48/64。普通ID≤0x7ff，extended≤0x1fffffff。位序明确：little从第0字节LSB向后计；big从第0字节MSB连续计，不采用隐含DBC Motorola sawtooth。每message只能一种计位约定，拒绝位重叠、范围溢出、同operation重复CAN地址或缺失字段。

数值物理值=`raw*scale+offset`；编码反变换必须整数可表示，否则拒绝（不无声截断或限幅）。有符号数使用声明宽度的二补数。simTimeSec明确允许≤1微秒分辨率量化并精确核验回读误差≤1微秒，其他数字不自动舍入。boolean必须scale1/offset0/unsigned、实际值0或1。数字 `textOffset/textBytes=null`。

字符串字段codec=utf8、scale1/offset0/unsigned，位宽按字节对齐。`textBytes`是显式固定总字节数、`textOffset`是本片偏移；完整runId/vehicleId/型号/序列号/固件/软件/映射版本/SHA以UTF8分片并NUL尾填充，超长拒绝，不hash截断、不把缺片补成真实身份。所有分片必须无缺失或重复地覆盖声明长度；跨消息同名数值不能重复，operation/requestSequence相关字段除外。

所有片段都必须包含 `operation`（code，1=check/2=frame/3=emergency-stop）与 `requestSequence`（count，至少16位），接收仅收当前操作/当前请求序号。每operation TX/RX必须含 `mappingVersion`和`mappingSha256`完整原文。frame双向必须显式映射并回显六个完整字段：`header.contractVersion`（utf8）、`header.runId`（utf8）、`header.vehicleId`（utf8）、`header.frameId`（frame）、`header.simTimeSec`（s）、`header.deadlineMs`（ms）。缺 contract/deadline 的旧四字段布局登记即拒绝；不能由 adapter 复填字段绕过网关严格帧头核验。物理设备必须实现该版本布局，不能把操作号当成未知设备的通用命令发送。

CAN adapter 对六个实际解码字段逐项验证；除 simTimeSec 外必须精确等于本次请求。simTimeSec 的 wire 解码值先按原合同验证误差≤1微秒，然后对上层规范回请求时间；当前帧证据保留规范时间，不额外存原始量化 wire 时间，不把该规范值声称为逐位相同的 wire 原值。其余返回字段全部来自已验证的设备片段。错合同、错deadline、丢字段或超过时间误差均失败并关闭Bus。

check/frame接收必含：

| path | unit/含义 |
| --- | --- |
| status.model/serialNumber/firmwareVersion/softwareVersion/mappingVersion | utf8，逐项等于注册精确版本 |
| status.powered/interlock/signalReadback/emergencyStopTestPassed/fixtureOnly/emergencyStop | bool；电源、联锁、回读、急停自检、夹具、急停状态 |
| status.heartbeatSequence | count，必须真实增长 |
| status.voltage | V，在注册上下限 |
| status.temperatureC | degC，在注册温度上限 |
| status.faultCode | code，0无故障；非零进入既有faultCodes安全拒绝 |

frame TX/RX还须映射所有原signal-map对应 `signals.<name>`，方向/单位与原冻结map一致。示例sensor数据只可数值标量；图像/点云artifact引用不能塞入CAN标量，必须另行获批的真实传感器传输方案。急停RX必须 `emergencyStop`/`applied`两个bool，缺回执从不标记hardwareStopConfirmed。

一次exchange按同一deadline发送所有片段并完整接收；过滤目标CAN地址、排空有界陈旧队列，丢片/错序号/同request冲突/错误帧/远程帧/FD或长度不符/映射或硬件身份变化/帧回显不符即失败并关闭Bus。原HilDevices继续电源、温度、心跳、联锁、帧连续、输出范围、deadline校验，失败进入急停尝试+安全停车证据与资源释放；不把未确认急停写成成功。

`virtual`/`virtualcan`/`udp_multicast`接口强制fixtureOnly，体检blocked不可正式bind。单元测试可注入bus_factory/message_factory覆盖真实编码与完整收发状态机，这只证明软件协议，不作物理域控制器身份、总线时延、供电/急停联锁或HIL验收。`hardwareAccepted`/`productionAccepted`保持false；真实设备需厂商/用户精确映射、线束/电源/通道配置和实测证据。
