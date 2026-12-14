# 车辆物理参数登记与复核

适用总规格 §74.1。车辆模型页沿用资源库权限及版本。档案用于对照 CARLA 配置与独立车辆资料。登记、编辑、导出均不改写车辆、场景或 Run。工程验收遵循[生产基线第 4 节](verification/hil-production-baseline-v1.md)，[本次验证记录](verification/vehicle-physics-2026-12-14.md)只覆盖登记和读取。

## 从原生车辆采集

在项目根目录使用已安装项目依赖的 Python 3.12，确保当前解释器优先加载与服务端相同的 CARLA 1.0 Python 包。旧版 SDK 不能用于该工具。先以不同文件名采集两次。输出文件必须不存在。

```powershell
$tool = 'backend/scripts/vehicle_physics_profile.py'
.venv312\Scripts\python.exe $tool capture --carla-port 2000 --gateway-port 8001 --out vehicle-a.json
.venv312\Scripts\python.exe $tool capture --out vehicle-b.json
.venv312\Scripts\python.exe $tool verify vehicle-a.json
```

工具只连接本机回环，使用网关当前自车。先后读取网关、世界、Actor 和快照，要求两端均为异步世界，来源一致、时钟不倒退、网关时钟年龄不超过 1 s、快照速度模不超过 0.01 m/s。两次读取原生参数，要求静态字段相同，轮心位移不超过 2 mm。这些是采集有效性检查，不是动力学精度限值。采集不暂停世界，记录的是帧区间。命令失败退出非零，不回退到默认车型或演示数据。

## 登记独立原始资料

复制[空白输入模板](vehicle-physics-reference.template.json)，针对一个车型版本和一个载荷逐项填写。模板中的空值故意无法通过校验。仅保留 `centerOfMassSettingM` 和各轮 `frictionMultiplier` 为 null。四轮胎压或温度不一致等本版无法无损表示的工况须保留原始记录并另行评审，禁止取均值填报。原件可为包含测量报告和校准证书的不可变资料包。

```powershell
.venv312\Scripts\python.exe $tool reference measured.json --document original.zip --out reference.json
.venv312\Scripts\python.exe $tool verify reference.json --document original.zip
```

工具逐字节计算非空原件的 SHA-256。已有 `documentSha256` 时必须相同，原件不上传。管理端只校验参数摘要、字段与数据一致性。未带 `--document` 的复核只检查当前参数档案，结果中 `documentChecked` 为 false。摘要不能认证签发单位、原件真实性、人工录入准确性或实车精度。需人工核对原件、签名、版本、载荷、采集日期、坐标、计量不确定度和留出集隔离情况。

## 版本操作

1. 在「车辆模型」选择「导入」，选择 UTF-8 JSON 文件或粘贴内容。文件选择上限 2 MiB。也可将整包 POST 至 `/api/v1/resources/import`。每次导入都分配新 ID、v1 和空历史。外部能力标记、历史及版本号不继承。
2. 点击资源行核对参数、来源、摘要及四轮。更新时在「编辑」中替换完整的 `resource.config`。PUT `/api/v1/resources/{id}` 提交 `config` 及打开编辑器时的 `expectedVersion`。配置变化才升版，沿用最近 20 个历史版本上限。409 后先刷新复核。禁止把原生档案覆盖为参考档案、替换车型蓝图或清空已有档案。另建资源处理不同车型和来源。
3. 切换历史版本仅改变查看内容。导出使用当前版本并包含保留的历史。须在历史轮换前另行冻结试验所用的资源包和原件。重启时校验当前和保留的档案及版本连续性，损坏记录不加载，保留磁盘文件并告警。删除资源仍受原权限与引用约束，资源库不能替代不可篡改档案库。

## 字段、单位及约束

`config.physicsProfile` 版本为 `aw-hil.vehicle-physics/1`，拒绝未知字段、非有限数、数字字符串和布尔数值混用。车型蓝图 `vehicle.tesla.model3` 绑定目录 `tesla-model3`，其他四轮蓝图绑定 `carla-vehicle`，不改变原目录角色。旧 `config.dynamics` 为编辑器草稿，不能与档案同存。

| 字段组 | 来源和检查 |
| --- | --- |
| `source.kind=carla-native` | `engineVersion=1.0`，`blueprintId`、UUID `gatewayId`、十进制字符串 `worldId`、正整数 `actorId`、`frameStart/End`（即 `frameStart` 与 `frameEnd`）、UTC `observedAt`。世界 ID 不经过浮点数。 |
| `source.kind=reference` | `blueprintId`、文件编号与摘要、车型版本、载荷、前后轴荷、轮胎规格、胎压 (0, 2000] kPa、胎温 (−273.15, 300] ℃、ESC 开关、驱动标定编号、制动及转向系统。文字字段必填。轴荷总和对质量允许的录入偏差为 max(1 kg, 1%)。 |
| `massKg`、`wheelbaseM` | (0, 10000] kg、(0.5, 10] m。原生轴距按前后轴轮心中点三维距离计算，含悬架位移，复算容差 0.000001 m。每轴轮距 (0.25, 5] m，前后横向同向，纵向投影及同侧跨距偏差不超过 0.25 m。 |
| 重心 | 原生 `centerOfMassSettingM` 是 `center_of_mass` 的车体设置，可能为相对偏移，不能直接解释为实测重心。参考 `centerOfMassM` 以后轴中心地面投影为原点，x 向前且在两轴之间，y 向右且绝对值 ≤2 m，z 向上且在 0.05–1.5 m。两者另一项必须为 null。 |
| `wheels` | 按 FL、FR、RL、RR 排列。原生要求索引 0–3、世界轮心米值和 `frictionMultiplier` 0–100。参考不填原生索引和轮心，倍率为 null。倍率不代表路面 μ。 |
| 四轮尺寸和执行配置 | `radiusM/widthM` 均为 (0, 2] m，由原生 cm 除以 100。行车和驻车最大力矩各 0–100000 N·m，最大轮转角 0–90°。逐轮记录转向、制动、驻车、ABS 和牵引力控制开关。至少有一个有效制动轮及一个有效转向轮。配置上限无法代替力矩或轮角实测。 |

参数摘要覆盖档案自身除 `sha256` 以外的显式字段。经[严格模型](../services/platform-api/app/vehicle_physics.py)校验，整数值浮点数（含负零）转整数，Python 3.12 `json.dumps` 按键排序、ASCII 转义、无多余空白、禁止非有限值，UTF-8 字节取 SHA-256。使用随附工具生成，避免跨语言浮点格式差异。
