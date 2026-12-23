# 阶段6权威导出身份修复报告

独立复验发现：同一不可变版本分别调用`/validate`、`/bundle`、`/esmini`时，服务端`xosc_export._generated_at`原先按当前微秒生成不同XOSC，前端严格SHA会拒绝下载，离线作业也可能以不同输入摘要受理失败。此次登记S6-D07并做最小修复。

`api/app/authoritative_export.py:version_generated_at`现在只接受权威版本`createdAt`的真实ISO时间，必须带`Z`或合法`±HH:MM`时区（含小时00–23、分钟00–59），转换为固定UTC微秒字符串。权威版本缺失、无时区、无效日期/偏移或超精度立即以`version.createdAt`、409拒绝；不使用场景环境日期、服务器当前时间、epoch或客户端自报字段。`ExportLibrary.resolve`把该值放入同一权威请求闭包的`generatedAt`，四个HTTP入口复用它；纯离线CLI默认行为未改。

新增隔离API测试覆盖：5种时区/精度归一、20种缺失/坏值、4个HTTP入口×6类坏时间提前拒绝、环境时刻与版本生成时刻分离、禁止HTTP编译读取wall clock、`/validate → /bundle → /scene-pipeline/export-xosc → /validate → /esmini`实际生成XOSC字节和SHA完全一致、manifest及FileHeader的UTC时间一致、原件平台调用全部GET、job取消后清理确认。测试使用已有`Platform`和`ControlledRunner`软件夹具，不代表真实esmini或CARLA运行。

验证命令在模块venv中运行并显式设置既有roadgen/Pydantic环境：`pytest test_authoritative_export.py test_export_identity_stability.py test_tool_job_routes.py test_scene_editor_service.py test_xosc_export.py test_xosc_semantics.py test_stage4_road_export.py -q`，227 passed、0 failed、2既有依赖弃用警告，14.98秒。证据：[export-identity-api-final.txt](evidence/production-completion/stage6/export-identity-api-final.txt)。

门禁仍按成员级证据：XOSC、manifest及每个ZIP成员的SHA/CRC/版本身份稳定；ZIP容器条目的文件时间属于压缩元数据，当前契约未承诺整个ZIP二进制摘要稳定，未扩大范围或放松前端校验。`engineVerified=false`、`productionAccepted=false`保持。
