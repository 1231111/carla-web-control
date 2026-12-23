# 阶段2：真实制作资产发布与独立读回

本阶段仅验收制作资产链，不放行CARLA或整个平台。起点45234de，master直接实施；productionAccepted=false。

| 类型 | 平台资产/版本 | GLB字节 | 完整制作包字节 | 制作包SHA-256 |
|---|---|---:|---:|---|
| 车辆 | mdl-8f1246ea3112 / 1 | 13910804 | 28146518 | 80923c9ec91aed127c0d6c8775d1019c8f1b9496963f03ecf21d40bfbb4b2efa |
| 交通灯 | mdl-255639cabc26 / 1 | 1026976 | 651051 | 6f3a4e38dbff7be1cf412e0db9a81f3d513931bcd69a5665151cfd6f49b02544 |
| 行人 | mdl-f20dd3e22a39 / 1 | 30099276 | 104819126 | 35cb6e19b4e876f48c78f103085592e5f57423fbeff82deed47b0752a20b4173 |

现场通过既有草稿→上传源→冻结作业→Blender导出→独立重读→操作者签核精确交付→唯一平台资产发布，资产库独立GET精确版本和原字节。完整包包含源.blend、GLB、FBX、manifest、report、validation及车辆动力学快照，不用本地published目录替代。三条发布后重启8010，全部草稿/版本/摘要保持一致。

车辆为详细CarConcept外部原件，97可视网格，保留独立四轮/转向骨骼和实际蒙皮；已审核来源/许可和设计动力学实测几何。车辆证据：[vehicle-published.json](vehicle-published.json)。

交通灯为原创工程设计，53网格，真实灯杆/底座/螺栓/外壳/曲面遮光罩，独立红黄绿灯面/材质。尺寸为工程设计值，不冒充实测或光度认证；灯态控制未接通。源设计和工作台源分别保存，不覆盖旧原件。证据：[traffic-light-published.json](traffic-light-published.json)。

行人为Microsoft Rocketbox完整着装原件，原80骨/权重/拓扑、7张2048²贴图保持。原骨架制作站/走/跑原地设计循环，非动作捕捉或校准步态。每个动作在GLB/FBX重新导入后核对时长（2/1/0.666667秒）和五相位真实关节位置；核对所有使用纹理的精确浮点像素摘要及分辨率。FBX动作有明确序列化命名空间，Blender4.5槽位显式绑定；未以名字接近的动作替代。原始全质量来源GLB29,969,512字节替换旧JPEG88预览；历史报告标明被取代，实际来源预览不再降质。证据：[person-published.json](person-published.json)。

平台/场景API/前端原件预算统一128MiB，完整包压缩和解压预算256MiB，含资产的标准导出包512MiB；非资产XML/JSON/CSV预算保留。实际行人源41MB、FBX94MB、完整源与两种模型约165MB，预算调整有真实输入依据。仍拒绝重复/越界/链接成员、摘要不符、错误长度及截断。前端下载声明长度与实际字节不符也失败。请求有时限，不移除审批、所有权、解压和解析工作量门禁。

预览只播放选中原件动画，切换停止旧动作；暂停和资源释放真实生效。静态资产/场景编辑显示原件stand首帧，避免T形绑定姿态与审核站立包络不同；不播放或合成运行。页面明确“制作预览·非CARLA运行”。

## 现场失败与恢复

- 三类真实包分别篡改源文件和删除GLB，上传均422；重复发布409，错误凭据发布401；原版本/摘要/草稿修订保持。证据：[车辆](asset-failures-live.json)、[行人与灯](person-light-failures-live.json)。viewer/所有权及审核后换源由隔离HTTP/实际Blender回归覆盖。
- 真实内容预检保留原失败作业和修正后的BLOCKED作业，重复请求只返回原job；旧修订409、缺资产404。[content-preflight-live.json](content-preflight-live.json)。不是Cook成功证据。
- 最终8000制品platform-api-v2，8010制品scene-editor-v6，实际健康/登录/非零资产读回。ZIP和进程/重启结果：[asset-deployment.json](asset-deployment.json)。8001旧网关及CARLA未切换，无新Run。

## 验证

- Web765通过，类型/构建通过；动画与静态姿态及下载长度真实行为有回归。较大并发并行跑Python/Blender时出现短时限加载用例超时，空闲限制2worker后全量通过，未放宽断言。
- 场景API资产/建模/导出450通过；细分导出容量预算后22通过；平台相关80通过、129子断言。内容工具/独立交付12通过。
- 真实Blender行人/交通灯现场生成、GLB和FBX重新打开通过。首次行人FBX动画槽位失配、默认动画姿态和图像datablock重复已实际暴露并修正；不降低几何/像素/动画断言。
- 新Blender工具加--python-exit-code=1，脚本重读失败不再靠Blender默认零退出码报告成功。

## 当前阶段门禁与未验

阶段2制作/交付审核/平台发布/独立读回/完整性失败路径通过，允许进入阶段3场景剧本。原生人工质量门禁仍未通过，全部blueprintId=null、engineVerified=false、formalReady=false。云机连接方式仍待提供，未查远端Content/磁盘；UE导入/Cook/本机1.0挂载/蓝图/Actor、两个正式Run/评价归档回放/最终独立安装均未完成。不能宣称业务全链闭环。

![平台三类真实资产](person-published.png)

![现场原件奔跑预览，非CARLA运行](person-run-preview.png)
