"""Versioned product boundaries. A capability is never proof of a successful Run."""
from copy import deepcopy
import hashlib
import json
import os

VERSION = "2026.12.17.1"
_STATUS = {"supported", "partial", "unsupported", "blocked"}


def _entry(clause, path, status, level, application, readback, *limits):
    if status not in _STATUS or (status != "supported" and not limits):
        raise ValueError(f"invalid capability {clause}")
    return {"id": clause, "clause": clause, "productPath": path, "version": VERSION,
            "status": status, "evidenceLevel": level, "engineApplication": application,
            "readback": readback, "limitations": list(limits)}


_ENTRIES = [
    _entry("B1134", "/scenario-editor", "partial", "native-observation",
           "绑定现有 CARLA 地图", "地图名、世界 ID",
           "四类道路及损坏、施工、积水尚未逐项验证物理或观测影响"),
    _entry("B1135", "/scenario-editor", "partial", "software",
           "单车和四车共享六类参与者计划与行为调度", "种子、身份、触发、逐帧动作及清理回执",
           "同场执行仅离线验证。缺电动两轮车、原生违规组合及实车运动标定"),
    _entry("B1136", "/environments", "partial", "native-observation",
           "绑定原生天气", "天气字段和来源帧",
           "缺雪、动态路面附着和逐轮接触证据", "轮胎倍率不能证明路面 μ 的六点响应"),
    _entry("B1137", "/sensors", "partial", "native-observation",
           "原生通道绑定，支持隔离环境的激光雷达和毫米波雷达算法输入故障",
           "传感器身份、代次、原始与注入摘要、延迟实测、冻结来源、覆盖与锁停",
           "故障仅作用于算法输入，脏污仅模拟激光雷达强度衰减。缺相机故障、六类套件全参数应用与真实标定",
           "超声几何射线仅为近似观测"),
    _entry("B1138", "/vehicles", "partial", "native-observation",
           "正式入口统一绑定动力学档案：单车/制动/交通/计划生成/直创 Run 绑定 ego 档案，"
           "云控四车逐车绑定 V1-V4（或统一档案展开）；初始化逐车应用、两帧回读，停止逐车恢复",
           "全参数原始/目标/回读/恢复报告（逐轮展开、中文名与单位）、准备帧及漂移记录；"
           "CARLA 1.0/0.9.16 参数能力矩阵单一事实源，档案记录 targetCarlaVersion，"
           "保存与网关初始化双重拦截不支持/需真机核验字段",
           "0.9.16 多数字段尚需真机核验并被保守拦截；车体速度夹角不能替代质心侧偏",
           "缺双车型、双载荷实车标定集及独立留出集；真实 CARLA 写入/回读待 GPU 工作站验证"),
    _entry("B1139", "/scenario-editor", "partial", "configuration",
           "编辑、保存及标准文件校验", "场景版本、文件校验结果",
           "缺两种标准的逐元素执行及保真往返证据"),
    _entry("B1140", "/cloud-control", "blocked", "unverified",
           "自建云控与统一仿真运行时；四车逐车动力学档案绑定、冻结、应用/回读/恢复",
           "未部署时禁止写入；未绑定逐车档案的四车任务禁止创建/启动",
           "须显式启用隔离云控及空世界运行时，单车会话禁止注入"),
    _entry("B1142", "/algorithms", "partial", "software",
           "版本化在线契约及受限制动插件", "注册版本、输入输出与超时",
           "未覆盖任意离线程序和在线开发环境"),
    _entry("B1145", "/algorithms", "unsupported", "unverified",
           "单次绑定一个算法版本", "没有并行模块回执", "不支持并行算法独立启停"),
    _entry("B1151", "/tasks", "partial", "software",
           "独占执行、暂停、停止及未知结果对账", "租约、命令回执、步耗时及归档状态",
           "异常自动恢复和持续无丢失尚待长稳验证"),
    _entry("B1153", "/scenarios", "partial", "configuration",
           "搜索和绑定场景版本", "场景哈希与绑定校验",
           "缺高速、城市、乡村与全部规定工况的实跑覆盖"),
    _entry("B1166", "/resources", "blocked", "unverified",
           "未执行交付硬件帧率验收", "无目标硬件基准", "需独立验证单场景仿真帧率 ≥60 FPS"),
    _entry("B1180", "/resources", "blocked", "unverified",
           "未执行交付缓存验收", "无目标存储实测", "缓存读写各 ≤1 ms 须独立取证"),
    _entry("B1192", "/resources", "blocked", "unverified",
           "未执行交付集群验收", "无跨节点网络实测", "需验证端到端 ≤1 ms 及 80% 负载无丢包、无卡顿"),
    _entry("B1236", "/requirements", "partial", "documentation",
           "源码与构建说明", "版本及测试记录", "缺独立环境复建及运维移交记录"),
    _entry("B1237", "/requirements", "partial", "documentation",
           "可移交模块追踪", "源文件及接口映射", "关键模块尚未逐项完成交付验收"),
    _entry("B1238", "/requirements", "blocked", "documentation",
           "第三方组件核对", "依赖清单", "需核准地图、模型、CARLA 和 Unreal 源码许可与移交权"),
]


def registry_snapshot():
    entries = deepcopy(_ENTRIES)
    by_id = {entry["id"]: entry for entry in entries}
    if os.environ.get("AW_HIL_ENABLE_FLEET") == "1":
        by_id["B1140"].update(status="partial", evidenceLevel="software",
            engineApplication="四辆原生车辆通过本地签名 BSM 接入独立自建云控，按帧执行并确认调度",
            readback="逐车原生身份、输入、下行指令、控制回读、确认、误差与清理证据",
            limitations=["仅限隔离环境，须通过空世界预检。轨迹调整限车道内，缺目标台架长稳和生产验收"])
    modes = [
        {"id": "single-ai", "status": "partial", "reason": "软件在环，须通过原生场景和算法预检"},
        {"id": "multi-vut", "status": by_id["B1140"]["status"],
         "reason": by_id["B1140"]["limitations"][0]},
        {"id": "hil", "status": "blocked", "reason": "未绑定并验证真实控制器及其接口"},
    ]
    body = {"version": VERSION, "capabilities": entries, "modes": modes, "productionAccepted": False}
    body["sha256"] = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                               allow_nan=False).encode()).hexdigest()
    return body
