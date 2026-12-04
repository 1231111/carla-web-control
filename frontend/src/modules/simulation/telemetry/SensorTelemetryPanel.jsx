import { engineUi } from '../runtime/engineUi.jsx';
import React, { useEffect, useMemo, useRef, useState } from "react";
import { Activity, Camera, ChevronDown, ChevronUp, Radio, Radar, Satellite, ScanLine } from "lucide-react";
import {
  finiteNumber, formatCount, formatNumber, formatVector, hasTelemetrySnapshot,
  normalizeTelemetry, proximityReadings, validatedHistogram
} from "./telemetry.mjs";
import { normalizeDetection } from "./detection.mjs";
import { ReadableTelemetrySampler } from "./readableTelemetry.mjs";
import { UpdateDelaySampler, UPDATE_DELAY_EXPLANATION } from "./updateDelay.mjs";
import "./telemetry.css";

const SENSORS = [
  ["lidar", "LiDAR", "激光雷达", ScanLine], ["camera", "Camera", "摄像头", Camera],
  ["radar", "Radar", "毫米波雷达", Radar], ["gnss", "GNSS", "卫星定位", Satellite],
  ["imu", "IMU", "惯性测量", Activity], ["ultrasonic", "Ultrasonic", "超声波", Radio]
];

function DataRow({ label, children, className = "" }) {
  return engineUi(<div className={`sensor-data-row ${className}`}><span>{label}</span><strong>{children}</strong></div>);
}

function DistanceHistogram({ histogram }) {
  if (!histogram) return engineUi(<div className="sensor-histogram-empty">距离分布：等待点云数据</div>);
  const peak = Math.max(1, ...histogram.bins);
  return engineUi(<div className="sensor-histogram">
    <svg viewBox="0 0 224 31" role="img" aria-label="点云返回点距离直方图，基于展示样本">
      <line x1="0" y1="30" x2="224" y2="30" stroke="currentColor" opacity=".3" />
      {histogram.bins.map((count, index) => <rect key={index} x={index * 14 + 1} y={30 - count / peak * 27} width="11" height={count / peak * 27} rx="1">
        <title>{formatNumber(histogram.min + (histogram.max - histogram.min) * index / 16, 1)}–{formatNumber(histogram.min + (histogram.max - histogram.min) * (index + 1) / 16, 1)} m：{formatCount(count)} 点</title>
      </rect>)}
    </svg>
    <div><span>距离分布 · 展示样本</span><span>{formatNumber(histogram.min, 0)}–{formatNumber(histogram.max, 0)} m</span></div>
  </div>);
}

function SensorValues({ sensor, detection, currentMap }) {
  const { key, values, config, measuredHz } = sensor;
  if (!sensor.displayAvailable) return engineUi(<div className="sensor-not-connected">
    <strong>{sensor.status === "disabled" ? "传感器未启用" : sensor.status === "fault" ? "数据不可用" : "等待测量数据"}</strong>
    <span>{sensor.status === "disabled" ? "启用后显示真实测量" : sensor.status === "fault" ? "悬停查看故障详情" : "尚无当前来源的测量"}</span>
  </div>);
  if (key === "lidar") return engineUi(<>
    <DataRow label="点数" className="sensor-primary-value">{formatCount(values.point_count)}</DataRow>
    <DataRow label="线数 / 实测频率">{formatCount(config.channels)} 线 · {formatNumber(measuredHz, 1)} Hz</DataRow>
    <DataRow label="量程 / 配置转频">{formatNumber(config.range_m, 0)} m · {formatNumber(config.rotation_hz, 1)} Hz</DataRow>
    <DistanceHistogram histogram={validatedHistogram(values.histogram)} />
  </>);
  if (key === "camera") return engineUi(<div className="sensor-camera-values">
    <DataRow label="图像尺寸" className="sensor-primary-value sensor-resolution">{formatCount(values.width)} × {formatCount(values.height)}</DataRow>
    <DataRow label="采集 / 推理">{formatNumber(measuredHz, 1)} / {formatNumber(detection?.measuredHz, 1)} Hz</DataRow>
    <DataRow label="检测目标">{formatCount(detection?.count)}<span className="sensor-detection-status" title={detection?.message || detection?.label || "等待检测结果"}> · 检测</span></DataRow>
    <div className="sensor-camera-detections" title={detection?.detections.map(item => `${item.label} ${formatNumber(item.confidence * 100, 1)}%`).join("\n")}>
      {detection?.count === 0 ? "本帧未检出目标" : detection?.detections.slice(0, 2).map((item, index) => <span key={index}>{item.label} {formatNumber(item.confidence * 100, 1)}%</span>)}
    </div>
    <div className="sensor-capability-note sensor-model-note" title={`${detection?.model || "—"} · 相机视场 ${formatNumber(config.fov_deg, 0)}° · ${detection?.message || detection?.label || "主画面使用同帧图像与检测结果"}${detection?.displayRetained ? " · 保留末次结果" : ""}`}>{detection?.displayAvailable ? `模型推理 ${formatNumber(detection.inferenceMs, 0)} ms` : "等待模型输出"}</div>
  </div>);
  if (key === "radar") {
    const returns = Array.isArray(values.returns) ? values.returns.filter((item) => item && typeof item === "object").slice(0, 3) : [];
    return engineUi(<>
      <DataRow label="雷达回波" className="sensor-primary-value">{formatCount(values.detection_count)}</DataRow>
      <div className="sensor-radar-returns">
        {returns.length ? returns.map((item, index) => <DataRow label={`R${index + 1}`} key={index}>{formatNumber(item.depth_m, 1)} m · {formatNumber(item.velocity_mps, 1)} m/s</DataRow>) : <div className="sensor-capability-note">{values.detection_count === 0 ? "当前帧无雷达回波" : "等待回波距离与径向速度"}</div>}
      </div>
      <DataRow label="实测频率">{formatNumber(measuredHz, 1)} Hz</DataRow>
    </>);
  }
  if (key === "gnss") return engineUi(<>
    <DataRow label="经度">{formatNumber(values.longitude_deg, 6)} °</DataRow>
    <DataRow label="纬度">{formatNumber(values.latitude_deg, 6)} °</DataRow>
    <DataRow label="海拔">{formatNumber(values.altitude_m, 2)} m</DataRow>
    <DataRow label="实测频率">{formatNumber(measuredHz, 1)} Hz</DataRow>
    <div className="sensor-capability-note" title={`仿真引擎 GNSS 按当前地图 OpenDRIVE geoReference 将仿真世界坐标转换为经纬度，并非物理GPS接收器或真实城市实测。${currentMap === "Town10HD_Opt" ? "当前地图 lat_0=0、lon_0=0，世界原点映射0°/0°，因此附近读数接近零。" : "真实地理位置取决于地图地理参考和标定。"}`}>仿真定位 · 地图地理参考</div>
  </>);
  if (key === "imu") {
    const compass = finiteNumber(values.compass_rad);
    return engineUi(<div className="sensor-vector-values">
      <DataRow label="加速度 · m/s²">{formatVector(values.accelerometer_mps2)}</DataRow>
      <DataRow label="角速度 · rad/s">{formatVector(values.gyroscope_radps)}</DataRow>
      <DataRow label="罗盘航向">{formatNumber(compass === null ? null : compass * 180 / Math.PI, 1)} °</DataRow>
    </div>);
  }
  if (key === "ultrasonic" && sensor.displaySource === "CARLA 几何射线") return engineUi(<>
    <div className="sensor-proximity-readings">{proximityReadings(sensor).map(reading => <div key={reading.position} data-proximity-state={reading.status}><span>{reading.position}</span><strong>{reading.label}</strong></div>)}</div>
    <div className="sensor-capability-note sensor-proximity-note" title={values.model_note || "依据仿真引擎几何射线，不是声学物理模型；量程内无命中显示 >量程，盲区内命中显示 <最小距离"}>近距射线测距 · 超声近似</div>
    <DataRow label="扫描 / 耗时">{formatNumber(measuredHz, 1)} Hz · {formatNumber(values.scan_duration_ms, 0)} ms</DataRow>
  </>);
  return engineUi(<div className="sensor-not-connected"><Radio size={24} aria-hidden="true" /><strong>未接入</strong><span>暂无超声波传感器数据</span></div>);
}

function SensorCard({ sensor, title, subtitle, icon: Icon, detection, currentMap, delay }) {
  const details = [
    `来源：${sensor.source || "—"}`,
    `展示样本来源：${sensor.displaySource || "—"}`,
    `原始状态：${sensor.label}${sensor.displayRetained ? " · 保留末次值" : ""}`,
    UPDATE_DELAY_EXPLANATION,
    `传感器 ID：${formatCount(sensor.sensorId)} · 父实体 ID：${formatCount(sensor.parentId)}`,
    `帧：${formatCount(sensor.frame)} · 测量仿真时间：${formatNumber(sensor.measurementTime, 3)} s`,
    `展示样本帧：${formatCount(sensor.displayFrame)} · 测量仿真时间：${formatNumber(sensor.displayMeasurementTime, 3)} s`,
    `后端接收年龄：${formatNumber(sensor.ageMs, 0)} ms`,
    `配置周期：${formatNumber(sensor.timing.periodMs, 1)} ms · 延迟门槛：${formatNumber(sensor.timing.delayedAfterMs, 0)} ms · 停更门槛：${formatNumber(sensor.timing.staleAfterMs, 0)} ms`,
    `页面已过：${formatNumber(sensor.transportAgeMs, 0)} ms；后端接收年龄不等于采集到显示总延迟`,
    sensor.message
  ].filter(Boolean).join("\n");
  return engineUi(<article className="sensor-telemetry-card" data-sensor={sensor.key} data-status={sensor.status} aria-label={`${title} 传感器数据`} title={details}>
    <header className="sensor-card-header">
      <div><Icon size={18} aria-hidden="true" /><h3>{title}</h3><span className="sensor-card-subtitle">{subtitle}</span></div>
      <span className="sensor-status sensor-delay-badge" data-delay-ms={delay?.ageMs ?? ""} title={details}>更新延迟 <b>{delay?.text ?? "--"}</b></span>
    </header>
    <div className="sensor-card-body">
      <div className="sensor-retained-note" aria-hidden="true" />
      <SensorValues sensor={sensor} detection={detection} currentMap={currentMap} />
    </div>
  </article>);
}

export default function SensorTelemetryPanel({ telemetry, detection, connected = false, sourceKey = null, currentMap }) {
  const [collapsed, setCollapsed] = useState(false);
  const [now, setNow] = useState(() => performance.now());
  const snapshotReceivedAtMs = useMemo(() => performance.now(), [telemetry]);
  const detectionReceivedAtMs = useMemo(() => performance.now(), [detection]);
  const sampler = useRef(null);
  if (!sampler.current) sampler.current = new ReadableTelemetrySampler();
  const delaySampler = useRef(null);
  if (!delaySampler.current) delaySampler.current = new UpdateDelaySampler();
  const sensors = useMemo(() => normalizeTelemetry(telemetry, { connected, now, snapshotReceivedAtMs }), [telemetry, connected, now, snapshotReceivedAtMs]);
  const cameraDetection = useMemo(() => normalizeDetection(detection, { connected, now,
    cameraId: sensors.camera.sensorId, parentId: sensors.camera.parentId, receivedAtMs: detectionReceivedAtMs }),
    [detection, connected, now, sensors.camera.sensorId, sensors.camera.parentId, detectionReceivedAtMs]);
  const display = sampler.current.update(sensors, cameraDetection, { now, connected, sourceKey, rawSensors: telemetry?.sensors });
  const delays = delaySampler.current.update(telemetry, { now, receivedAtMs: snapshotReceivedAtMs, connected, sourceKey });
  const awaitingBackend = connected && !hasTelemetrySnapshot(telemetry);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(performance.now()), 100);
    return () => window.clearInterval(timer);
  }, []);

  return engineUi(<section className={`sensor-telemetry-panel${collapsed ? " is-collapsed" : ""}`} data-testid="sensor-telemetry-panel" aria-label="传感器数据">
    <header className="sensor-telemetry-header">
      <div className="sensor-telemetry-heading"><Activity size={16} aria-hidden="true" /><h2>传感器数据</h2><span className="sensor-telemetry-source">仿真引擎</span><span className="sensor-display-cadence">读数每秒更新</span></div>
      <div className="sensor-telemetry-summary">{awaitingBackend && <span className="sensor-telemetry-backend-wait" title="当前后端服务尚未提供传感器测量摘要">等待后端遥测</span>}<span title={UPDATE_DELAY_EXPLANATION}>延迟每3秒更新</span><button type="button" onClick={() => setCollapsed((value) => !value)} aria-expanded={!collapsed} aria-controls="sensor-telemetry-content">{collapsed ? <ChevronUp size={15} /> : <ChevronDown size={15} />}{collapsed ? "展开" : "收起"}</button></div>
    </header>
    {!collapsed && <div id="sensor-telemetry-content" className="sensor-telemetry-content">
      <div className="sensor-telemetry-grid">{SENSORS.map(([key, title, subtitle, Icon]) => <SensorCard key={key} sensor={display.sensors[key]} title={title} subtitle={subtitle} icon={Icon} detection={key === "camera" ? display.detection : null} currentMap={currentMap} delay={delays[key]} />)}</div>
    </div>}
  </section>);
}
