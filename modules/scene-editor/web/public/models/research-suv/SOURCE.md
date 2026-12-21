# 三维自车示意资源

本目录既有、已验证的 GLB（原 React `frontend/` 副本已于重构阶段1删除，字节由固定哈希基线锁定）及其许可证、NOTICE和来源记录，供Vue原生视口使用。GLB SHA256为 `b12610667f9ee1b6b5095df8bf5845c315507948a7a80018a6009bf46090ab5b`，5,334,328字节，21个mesh、149712三角形；没有改网格、贴图或采用原图片billboard。

原始模型来自Autoware Foundation公开 `sample_vehicle_launch/sample_vehicle_description/mesh/lexus.dae` 和 `lexus.jpg`，上游声明Apache-2.0，原LICENSE/NOTICE保留；源DAE/JPG/URDF及校验记录在项目 `docs/models/research-suv-source/`，详细修改说明在 `docs/models/research-suv-model-card.md`。

它用于自车位置与方向示意，不是当前实际Actor精确外观或雷达回波。顶台、支脚、轮毂与圆柱雷达为示意附件。模型车头-Z、Y向上、底部0，按实际bbox宽长等比缩放及完整姿态对齐底部；底盘和车顶设备分开拟合，不能把SUV压扁为轿车比例。不得将图形模型的几何用作真实测量/感知/动力学结果。
