# 阶段4道路与工具子任务报告

依据stage4-completion-design.md及stage4-road-scope.md实施R01～R04。本报告覆盖标准导出、旧兼容XODR校验、roadgen真实准入与进程所有权，不包含root/其他代理的runtime分段等效物理、编辑器100Actor或前端验收。未运行CARLA或部署现场8010；productionAccepted=false。

## 结果

1. XOSC标准导出先用纯材料守卫逐道路/全部driving车道核对完整原件与声明区间，才允许非空segments。均匀读回显式全覆盖区间、真正变化和邻接段均能导出含原始XODR的完整ZIP并独立重新编译闭包。错材料、错道路/区间、缺材料/空路网即使重算文件与文档SHA仍拒绝。OSC仍为用户有来源的全局无量纲scale，分段μ保留真实XODRmaterial，物理接触未验标记不变。
2. validate-xodr统一实际ASAM1.6.1/受支持语义validator；NaN长度及width+border错误明确顶层passed=false。旧三模板原件不变，旧summary结构结果保留且标legacy-structural；新增standardValidation反映旧产物roadMark/material顺序不符合完整XSD。下载响应明确级别/标准状态，不把旧产物冒充新版六模板。
3. roadgen改为await生成并复用stage2 run_process的Windows Job/POSIX组、有限双流、取消和清理证据。真实Node24/Pyodide0.28.3/roadgen0.47.3-dev.3版本及所有锁定文件/EXE/发布脚本SHA前后检查；probe/生成共享原单槽，配置不允许多槽。总事务15秒及五秒回收预留不扩大，无第二队列。SDK与引擎无变化。
4. stdin禁用，服务端参数只存独占cwd的64KiB JSON，工具入口参数固定；env由服务端白名单提供、剥离Node preload，Stage2 owner新增可选env默认None兼容原esmini。取消不释放线程/目录，原owner经过shield仍等待验证结束；未知清理保原dir/slot并提供证据。无自动重试。

## 实物与测试

- 开工基线122项通过；六模板实际生成/三车道标线/路肩/人行道/信号位姿/完整XSD、拓扑及字节原件导出证据为road-facts.py/.json。cross真实左12/直12/右12，T左6/直6/右6，已有能力没有重做。
- 新材料/旧入口/进程故障与相关既有范围中间201项通过，2既有弃用警告；初版两个WASM进程导致实际期限不足，已合并为单次真实加载，不增加15秒。进程fixture首轮0.8秒未等三层启动被拒，改3秒只用于测试启动链，产品期限不变。
- 全模块中间786项通过，最新保目录/重复取消/slow-validation新增后的最终日志为 `evidence/production-completion/stage4/module-full-road-final.txt`。root需引用最终实际计数，不能用中间结果替代。
- stage2进程测试新增Unicode环境/父环境不变及坏env拒绝；roadgen进程测试覆盖真实子孙timeout/cancel、双流输出上限、错版本、缺node、脚本执行期篡改、单槽、health不阻塞、未知清理目录保留和重复取消等待验证线程。独立11项最新通过25.59秒，最终全量仍需核对。
- 锁定esmini3.13.0实物完成六模板及一条真正分段直路共7项复读，每项1秒、实际21帧CSV，实体/时钟/有限值/初速/产物SHA及进程清理全部passed。ZIP原件逐字节保留、导入重新编译通过。完整报告为 `evidence/production-completion/stage4/road-esmini.py/.json`。

esmini使用明确软件协议Actor/OSC夹具，仅证明外部工具真实复读，不证明真实模型、路线跟踪、信号原生控制、XODR分段材料在播放器或CARLA的物理作用。ScenarioRunner未配置仍未验。CARLA真机/接触摩擦及最终生产签收未验，正式运行回执另由唯一runtime判定。
