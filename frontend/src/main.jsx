import { engineUi } from './modules/simulation/runtime/engineUi.jsx';
import { displayEngineText } from './modules/simulation/runtime/displayEngineText.mjs';
import { normalizeDeliveredMessage } from './modules/simulation/runtime/deliveryAge.mjs';
import React, { useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import * as THREE from "three";
import {
  AlertTriangle,
  Bot,
  Car,
  Database,
  Gamepad2,
  Map,
  Menu,
  Pause,
  Play,
  Power,
  Radar,
  RefreshCw,
  Route,
  Send,
  Server,
  Shield,
  Video,
  Workflow,
  X
} from "lucide-react";
import "./styles.css";
import mpegts from "mpegts.js";
import LidarViewport from "./modules/simulation/lidar/LidarViewport";
import SensorTelemetryPanel from "./modules/simulation/telemetry/SensorTelemetryPanel";
import ConnectionBadge from "./modules/simulation/telemetry/ConnectionBadge";
import { connectionObservation } from "./modules/simulation/telemetry/connectionHealth.mjs";
import DrivingDetectionView from "./modules/simulation/telemetry/DrivingDetectionView";
import { mergeSensorChannel } from "./modules/simulation/runtime/sensorChannel.mjs";
import { drivingMetrics, formatDrivingValue, RetainedDrivingMetrics, steeringDisplayAngle } from "./modules/simulation/runtime/drivingMetrics.mjs";

// 统一走同源相对路径：开发环境由 vite proxy（/api、/ws → 127.0.0.1:8001）转发，
// 生产环境前后端同源直连。之前开发时直连 http://127.0.0.1:8001 属于跨源请求，
// 浏览器要对每个请求走 CORS 预检、且不复用页面已建立的连接，慢后端下会把
// 6 条并发连接占满，点云/道路数据直接排不上队（画面一直是空的）。
const API_ORIGIN = "";
const API = `${API_ORIGIN}/api`;
// 视频流不能走同源代理：MJPEG(multipart/x-mixed-replace) 和 H.264(MPEG-TS 长连接)
// 经 vite/http-proxy 转发会被缓冲截断，<img>/<video> 拿到的是空流（左屏全黑）。
// 这两条走直连；普通接口仍走同源相对路径，避免跨源预检压满连接。
const STREAM_ORIGIN = window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost"
  ? "http://127.0.0.1:8001"
  : "";
const CAMERA = `${STREAM_ORIGIN}/api/camera.mjpg`;
// H.264 硬编码流（MPEG-TS）：浏览器经 mpegts.js 走 MSE 硬解，带宽比 MJPEG 低一个数量级，高清更流畅。
const CAMERA_H264 = `${STREAM_ORIGIN}/api/camera.h264`;
const WS_URL = `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/ws`;
const weatherOptions = ["ClearNoon", "CloudyNoon", "WetNoon", "HardRainNoon", "ClearSunset", "SoftRainSunset"];
const weatherLabels = {
  ClearNoon: "晴天正午",
  CloudyNoon: "多云正午",
  WetNoon: "湿滑路面",
  HardRainNoon: "强降雨",
  ClearSunset: "晴天日落",
  SoftRainSunset: "小雨日落"
};
const streamLabels = { fast: "低延迟", balanced: "均衡", sharp: "高清", ultra: "超清", "2k": "2K超清" };
// 引擎渲染档位（shared/config.py 的 RENDER_PROFILES），改它要重启引擎，所以这里只读展示。
const renderLabels = { low: "低", medium: "中", high: "高", epic: "极高", cinematic: "影视级" };
const sensorLabels = { camera: "相机", lidar: "激光雷达", radar: "毫米波雷达", gnss: "卫星定位", imu: "惯导" };
const faultLabels = { none: "正常", black: "遮挡黑屏", freeze: "画面冻结", noise: "噪声干扰", offline: "传感器失灵" };
const entityTypeLabels = { pedestrian: "行人", obstacle: "障碍物", traffic_sign: "交通标志", traffic_light: "红绿灯", npc_vehicle: "NPC车辆" };
const sceneModelLibrary = [
  { type: "pedestrian", name: "成年行人", description: "横穿/静止行人", blueprint: "walker.pedestrian.*" },
  { type: "npc_vehicle", name: "仿真车辆", description: "前车/对向车/静止车", blueprint: "vehicle.audi.a2" },
  { type: "obstacle", name: "道路障碍物", description: "锥桶、路障、施工障碍", blueprint: "static.prop.constructioncone" },
  { type: "traffic_sign", name: "交通标志", description: "停止、限速、警示牌", blueprint: "static.prop.trafficwarning" },
  { type: "traffic_light", name: "红绿灯", description: "优先使用地图路口红绿灯", blueprint: "traffic.traffic_light*" }
];
const modelAssetEntityTypes = ["pedestrian", "npc_vehicle", "obstacle"];
const defaultBlueprintOptions = {
  pedestrian: ["walker.pedestrian.0007", "walker.pedestrian.*"],
  npc_vehicle: ["vehicle.audi.a2", "vehicle.lincoln.mkz_2017", "vehicle.tesla.model3", "vehicle.*"],
  obstacle: ["static.prop.constructioncone", "static.prop.streetbarrier", "static.prop.trafficwarning", "static.prop.warningconstruction"]
};
const panelTabs = [
  { key: "runtime", label: "总览", icon: Shield },
  { key: "scene", label: "场景", icon: Map },
  { key: "ai", label: "设备", icon: Bot },
  { key: "drive", label: "车辆", icon: Gamepad2 },
  { key: "sensor", label: "传感", icon: Radar },
  { key: "task", label: "报告", icon: Database }
];
const testTemplates = {
  perception: {
    name: "前方50米行人感知安全测试",
    scenario: "城市道路行人横穿",
    deviceType: "前向感知设备",
    assertion: "1秒内识别行人；距离误差≤3米；不得漏检",
    description: "在被测车前方50米布置行人，验证感知设备的目标检测、距离估计和响应延迟。"
  },
  voiceCabin: {
    name: "语音控制空调执行测试",
    scenario: "静止车辆座舱控制",
    deviceType: "语音识别/座舱控制设备",
    assertion: "识别正确；2秒内执行；不得误触发车窗/车灯",
    description: "注入语音命令“打开空调并设置22度”，验证语音理解和虚拟空调执行器反馈。"
  },
  voiceDrive: {
    name: "语音控制车辆低速行驶测试",
    scenario: "封闭道路低速控制",
    deviceType: "语音控制驾驶设备",
    assertion: "车辆前进10米后停止；速度≤10km/h；不得碰撞",
    description: "注入语音命令“车辆前进10米后停止”，验证控制指令安全边界和车辆响应。"
  }
};

function displayError(message) {
  if (!message) return "";
  const text = String(message);
  if (text.includes("time-out") && text.includes("simulator")) {
    return "连接 仿真引擎 超时：请确认后台服务已启动，RPC 端口 2000 可访问，并等待仿真世界加载完成。";
  }
  if (text.includes("Connection refused")) {
    return "无法连接 仿真引擎：后台服务未启动或端口不可访问。";
  }
  if (text.includes("failed to connect")) {
    return "连接 仿真引擎 失败：请检查 仿真引擎 进程和 RPC 端口。";
  }
  return displayEngineText(text);
}

async function request(path, options = {}) {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), options.timeoutMs || 45000);
  try {
    const response = await fetch(`${API}${path}`, {
      method: options.method || "GET",
      headers: options.body ? { "Content-Type": "application/json" } : undefined,
      body: options.body,
      signal: controller.signal
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${path}`);
    }
    return await response.json();
  } catch (error) {
    if (error?.name === "AbortError") {
      throw new Error(`请求超时：${path}`);
    }
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

function Field({ label, children }) {
  return (
    engineUi(<label className="field">
      <span>{label}</span>
      {children}
    </label>)
  );
}

function simulationHint(status) {
  if (!status?.runtime?.running) return { title: "仿真引擎 后台未启动", detail: "请先启动 仿真引擎 后台服务。" };
  if (!status?.runtime?.rpc_port_open) return { title: "等待 仿真引擎 RPC 端口", detail: "后台进程正在加载地图和渲染服务。" };
  if (!status?.connected) return { title: status?.phase || "等待连接 仿真引擎 世界", detail: status?.phase_detail || "点击连接后由后台任务建立 仿真引擎 Python SDK 会话。" };
  if (!status?.camera_online) return { title: "正在创建摄像机", detail: "仿真引擎 世界已连接，正在准备 RGB 摄像机。" };
  if (!status?.has_frame) return { title: status?.phase || "等待摄像机第一帧", detail: status?.phase_detail || "摄像机已创建，等待图像帧返回。" };
  return { title: "仿真引擎 摄像机流已就绪", detail: "实时画面正在由后台推送。" };
}

function editorPointToEntityPosition(clientX, clientY, rect) {
  const xRatio = Math.max(0, Math.min((clientX - rect.left) / rect.width, 1));
  const yRatio = Math.max(0, Math.min((clientY - rect.top) / rect.height, 1));
  return {
    distance_ahead: Math.round(10 + yRatio * 120),
    // 屏幕左侧为负值，屏幕右侧为正值；后端按被测车自身右方向解释这个值。
    lateral_offset: Number(((xRatio - 0.5) * 12).toFixed(1)),
    xPercent: Number((xRatio * 100).toFixed(2)),
    yPercent: Number((yRatio * 100).toFixed(2))
  };
}

function entityPositionToEditorPoint(entity) {
  const distance = Number(entity.distance_ahead ?? 40);
  const lateral = Number(entity.lateral_offset ?? 0);
  return {
    left: `${Math.max(8, Math.min(92, 50 + (lateral / 12) * 100))}%`,
    top: `${Math.max(12, Math.min(88, ((distance - 10) / 120) * 100))}%`
  };
}

function CameraFeed({ cameraKey, hasFrame, mjpgSrc, h264Src }) {
  const [mode, setMode] = useState("h264"); // "h264" | "mjpg"
  const videoRef = useRef(null);

  // H.264 播放失败（后端未装 PyAV / 浏览器不支持 MSE）时降级到 MJPEG。
  const fallbackToMjpg = () => {
    if (mode !== "h264") return;
    setMode("mjpg");
  };

  useEffect(() => {
    if (mode !== "h264") return undefined;
    const video = videoRef.current;
    if (!video) return undefined;
    video.autoplay = true;
    video.muted = true;
    video.playsInline = true;
    let player = null;
    let stopped = false;
    let watchdog = 0;
    const giveUp = () => {
      if (stopped) return;
      stopped = true;
      window.clearTimeout(watchdog);
      try {
        if (player) player.destroy();
      } catch (error) {
        // 忽略销毁时的异常
      }
      player = null;
      setMode("mjpg");
    };
    const onPlaying = () => window.clearTimeout(watchdog);
    const onError = () => giveUp();
    video.addEventListener("error", onError);
    video.addEventListener("playing", onPlaying);
    const url = `${h264Src}?t=${cameraKey}`;
    if (mpegts.isSupported()) {
      // Chrome/Edge/Firefox 原生播不了 MPEG-TS：用 mpegts.js 解 TS 走 MSE，
      // 浏览器硬解 H.264，高清才流畅；直接给 <video> 设 TS 地址只会静默失败再回落 MJPEG。
      try {
        player = mpegts.createPlayer(
          { type: "mse", isLive: true, url, hasAudio: false, hasVideo: true },
          {}
        );
        player.attachMediaElement(video);
        player.on(mpegts.Events.ERROR, giveUp);
        player.load();
        const playPromise = player.play();
        if (playPromise && playPromise.catch) playPromise.catch(giveUp);
      } catch (error) {
        giveUp();
      }
    } else {
      // Safari 等原生支持 MPEG-TS 的浏览器直接播；失败则降级 MJPEG。
      video.src = url;
      const playPromise = video.play();
      if (playPromise && playPromise.catch) playPromise.catch(giveUp);
    }
    // 5 秒还没播起来（后端无编码器 / 流中断），降级 MJPEG。
    watchdog = window.setTimeout(() => {
      if (video.readyState < 2 || video.paused) giveUp();
    }, 5000);
    return () => {
      stopped = true;
      window.clearTimeout(watchdog);
      video.removeEventListener("error", onError);
      video.removeEventListener("playing", onPlaying);
      try {
        if (player) player.destroy();
      } catch (error) {
        // 忽略销毁时的异常
      }
      player = null;
    };
  }, [mode, h264Src, cameraKey]);

  if (mode === "h264") {
    return (
      engineUi(<video
        ref={videoRef}
        className={hasFrame ? "camera-feed online" : "camera-feed"}
        muted
        playsInline
        autoPlay
        onError={fallbackToMjpg}
      />)
    );
  }

  return (
    engineUi(<img
      key={cameraKey}
      className={hasFrame ? "camera-feed online" : "camera-feed"}
      src={`${mjpgSrc}?t=${cameraKey}`}
      alt="仿真引擎 摄像机视频流"
    />)
  );
}

function SimulationStage({ connected, status, selectedMap, cameraKey, cameraEnabled = true, editableEntities = [], selectedEntityId, sceneEditing, onSelectEntity, onMoveEntity, onDropModel }) {
  const mountRef = useRef(null);
  const editorRef = useRef(null);
  const hasFrame = Boolean(status?.has_frame);
  const hint = simulationHint(status);
  const dragRef = useRef(null);

  useEffect(() => {
    if (!cameraEnabled || hasFrame) return undefined;
    const mount = mountRef.current;
    if (!mount) return undefined;
    const scene = new THREE.Scene();
    scene.fog = new THREE.Fog(0x07111d, 22, 95);
    const camera = new THREE.PerspectiveCamera(54, 1, 0.1, 160);
    camera.position.set(0, 7.8, 17);
    camera.lookAt(0, 0.2, -22);
    const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setClearColor(0x000000, 0);
    mount.appendChild(renderer.domElement);

    const group = new THREE.Group();
    scene.add(group);
    const road = new THREE.Mesh(
      new THREE.PlaneGeometry(28, 130),
      new THREE.MeshBasicMaterial({ color: 0x0b1825, transparent: true, opacity: 0.72 })
    );
    road.rotation.x = -Math.PI / 2;
    road.position.z = -30;
    group.add(road);
    const grid = new THREE.GridHelper(80, 40, 0x4df8ff, 0x174a5a);
    grid.position.set(0, 0.02, -26);
    grid.material.transparent = true;
    grid.material.opacity = 0.46;
    group.add(grid);
    const laneMaterial = new THREE.LineBasicMaterial({ color: 0xe8fbff, transparent: true, opacity: 0.9 });
    const lanePoints = [];
    [-5.2, 0, 5.2].forEach((x) => lanePoints.push(new THREE.Vector3(x, 0.06, 8), new THREE.Vector3(x, 0.06, -82)));
    group.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(lanePoints), laneMaterial));

    const blockMaterial = new THREE.MeshBasicMaterial({ color: 0x1d3550, transparent: true, opacity: 0.56, wireframe: true });
    const blocks = [];
    for (let i = 0; i < 18; i += 1) {
      [-18, 18].forEach((x) => {
        const h = 2.4 + ((i * 7) % 9);
        const block = new THREE.Mesh(new THREE.BoxGeometry(4.2, h, 4.2), blockMaterial);
        block.position.set(x + Math.sin(i) * 2.5, h / 2, -i * 8 - 6);
        group.add(block);
        blocks.push(block);
      });
    }
    const ego = new THREE.Mesh(
      new THREE.BoxGeometry(2.5, 0.85, 4.7),
      new THREE.MeshBasicMaterial({ color: connected ? 0x65ff99 : 0xffd166, transparent: true, opacity: 0.82, wireframe: true })
    );
    ego.position.set(0, 0.62, 2.1);
    group.add(ego);
    const scan = new THREE.Mesh(
      new THREE.TorusGeometry(5.8, 0.035, 8, 112),
      new THREE.MeshBasicMaterial({ color: 0x4df8ff, transparent: true, opacity: 0.66 })
    );
    scan.rotation.x = Math.PI / 2;
    scan.position.set(0, 0.18, 0.8);
    group.add(scan);
    const targetMaterial = new THREE.MeshBasicMaterial({ color: 0xff5577, transparent: true, opacity: 0.74, wireframe: true });
    const targets = [-6.8, -2.6, 3.4, 7.2].map((x, index) => {
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(1.8, 0.8, 3.4), targetMaterial);
      mesh.position.set(x, 0.7, -12 - index * 9);
      group.add(mesh);
      return mesh;
    });
    const resize = () => {
      const rect = mount.getBoundingClientRect();
      const width = Math.max(rect.width, 1);
      const height = Math.max(rect.height, 1);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      renderer.setSize(width, height, false);
    };
    let tick = 0;
    let raf = 0;
    const animate = () => {
      tick += 0.016;
      grid.position.z = -26 + ((tick * 12) % 4);
      road.position.z = -30 + ((tick * 10) % 6);
      ego.rotation.y = Math.sin(tick * 1.4) * 0.045;
      scan.rotation.z += 0.018;
      scan.scale.setScalar(1 + Math.sin(tick * 3.4) * 0.08);
      targets.forEach((mesh, index) => {
        mesh.position.z += 0.065 + index * 0.008;
        if (mesh.position.z > 7) mesh.position.z = -58 - index * 8;
      });
      blocks.forEach((block) => {
        block.position.z += 0.035;
        if (block.position.z > 12) block.position.z -= 150;
      });
      renderer.render(scene, camera);
      raf = requestAnimationFrame(animate);
    };
    resize();
    animate();
    window.addEventListener("resize", resize);
    return () => {
      window.removeEventListener("resize", resize);
      cancelAnimationFrame(raf);
      if (renderer.domElement.parentNode === mount) {
        mount.removeChild(renderer.domElement);
      }
      renderer.dispose();
      scene.traverse((item) => {
        if (item.geometry) item.geometry.dispose();
        if (item.material) item.material.dispose();
      });
    };
  }, [connected, hasFrame, cameraEnabled]);

  const beginDrag = (event, entity) => {
    event.preventDefault();
    dragRef.current = entity.id;
    onSelectEntity?.(entity.id);
  };

  const moveDrag = (event) => {
    if (!dragRef.current || !editorRef.current) return;
    const rect = editorRef.current.getBoundingClientRect();
    const position = editorPointToEntityPosition(event.clientX, event.clientY, rect);
    onMoveEntity?.(dragRef.current, position);
  };

  const endDrag = () => {
    dragRef.current = null;
  };

  const dropLibraryModel = (event) => {
    if (!sceneEditing || !editorRef.current) return;
    event.preventDefault();
    const entityType = event.dataTransfer.getData("application/aistar-entity-type");
    if (!entityType) return;
    const rect = editorRef.current.getBoundingClientRect();
    onDropModel?.(entityType, editorPointToEntityPosition(event.clientX, event.clientY, rect));
  };

  return (
    engineUi(<section className="stage">
      <div className="stage-sky" />
      {cameraEnabled && <CameraFeed
        cameraKey={cameraKey}
        hasFrame={hasFrame}
        mjpgSrc={CAMERA}
        h264Src={CAMERA_H264}
      />}
      {sceneEditing && (
        <div
          className={hasFrame || !cameraEnabled ? "scene-drag-layer edit-over-camera" : "scene-drag-layer"}
          ref={editorRef}
          onDragOver={(event) => event.preventDefault()}
          onDrop={dropLibraryModel}
          onPointerMove={moveDrag}
          onPointerUp={endDrag}
          onPointerLeave={endDrag}
        >
          <div className="road-editor-guide"><span>左侧</span><strong>被测车前方道路</strong><span>右侧</span></div>
          {editableEntities.map((entity) => {
            const point = entityPositionToEditorPoint(entity);
            return (
              <button
                key={entity.id}
                type="button"
                className={selectedEntityId === entity.id ? `entity-marker ${entity.entity_type} active` : `entity-marker ${entity.entity_type}`}
                style={{ left: point.left, top: point.top }}
                title={`${entityTypeLabels[entity.entity_type] || entity.entity_type}：前方 ${entity.distance_ahead}m，横向 ${entity.lateral_offset}m`}
                onPointerDown={(event) => beginDrag(event, entity)}
                onClick={() => onSelectEntity?.(entity.id)}
              >
                <span className={`entity-model ${entity.entity_type}`} aria-hidden="true">
                  <i />
                  <b />
                  <em />
                </span>
                <span className="entity-model-label">{entityTypeLabels[entity.entity_type] || entity.entity_type}</span>
                <span className="entity-distance">距目标车 {Math.round(entity.distance_ahead)}m</span>
              </button>
            );
          })}
        </div>
      )}
      {cameraEnabled && !hasFrame && (
        <div className="stream-note">
          <Video size={18} />
          <strong>{hint.title}</strong>
          <span>{hint.detail}</span>
        </div>
      )}
    </section>)
  );
}

function createEditorEntity(entity_type, index = 1) {
  const defaults = {
    pedestrian: { label: "静止成年行人", distance_ahead: 35, lateral_offset: 3.2, yaw_offset: -90, behavior: "static" },
    obstacle: { label: "障碍物", distance_ahead: 55, lateral_offset: 0.8, yaw_offset: 0, behavior: "static" },
    traffic_sign: { label: "交通标志", distance_ahead: 80, lateral_offset: 4.2, yaw_offset: -90, behavior: "static" },
    traffic_light: { label: "红绿灯", distance_ahead: 95, lateral_offset: 4.6, yaw_offset: -90, behavior: "signal" },
    npc_vehicle: { label: "NPC车辆", distance_ahead: 70, lateral_offset: 0, yaw_offset: 0, behavior: "static" }
  };
  const base = defaults[entity_type] || defaults.obstacle;
  return {
    id: `editor-${Date.now()}-${Math.random().toString(16).slice(2, 7)}-${index}`,
    entity_type,
    label: base.label,
    distance_ahead: base.distance_ahead + (index - 1) * 8,
    lateral_offset: base.lateral_offset,
    z_offset: entity_type === "npc_vehicle" ? 0.3 : 0.1,
    yaw_offset: base.yaw_offset,
    count: 1,
    spacing: 0,
    behavior: base.behavior,
    blueprint_filter: "",
    speed: 0
  };
}

function buildScenarioEntitiesFromEditor(entities) {
  return entities.map(({ id, ...entity }) => ({
    ...entity,
    distance_ahead: Number(entity.distance_ahead),
    lateral_offset: Number(entity.lateral_offset),
    z_offset: Number(entity.z_offset || 0.1),
    yaw_offset: Number(entity.yaw_offset || 0),
    count: 1,
    spacing: 0,
    speed: Number(entity.speed || 0)
  }));
}

// Real XYZ point cloud renderer. Controls remain in the function panel.
function RvizView(props) {
  return engineUi(<LidarViewport connected={props.connected} actors={props.actors} ego={props.ego} currentMap={props.currentMap} cameraGeometry={props.cameraGeometry} />);
}

// Autoware 式状态浮窗：叠加在 RViz 右上角，模仿 AutowareStatePanel 的深灰扁平风。
// 状态行用黄/绿/红/粉小圆点标注，主操作按钮用青色。数据来自后端实时 status。
function AutowareStatePanel({ connected, autopilot, speedKmh, emergencyStop, aiLoop, currentMap, phase, initiallyCollapsed = false }) {
  const [collapsed, setCollapsed] = useState(initiallyCollapsed);
  const speed = speedKmh === null || speedKmh === undefined ? "0.0" : Number(speedKmh).toFixed(1);
  const motionState = emergencyStop ? "紧急停车" : (autopilot ? "运行中" : "已停止");
  const motionTone = emergencyStop ? "danger" : (autopilot ? "ok" : "warn");
  const locTone = connected ? "ok" : "idle";
  const routeTone = currentMap ? "warn" : "idle";
  return (
    engineUi(<div className={collapsed ? "autoware-panel collapsed" : "autoware-panel"}>
      <div className="aw-head" onClick={() => setCollapsed((value) => !value)} title="点击折叠/展开">
        <span className="aw-title-dot" />
        <strong>车辆状态</strong>
        <em>{connected ? "● 在线" : "○ 离线"}</em>
        <button className="aw-collapse" type="button" aria-label="折叠">{collapsed ? "▾" : "▴"}</button>
      </div>
      {!collapsed && (
        <div className="aw-body">
          <div className="aw-toggle-row">
            <span>控制使能</span>
            <i className={connected ? "aw-switch on" : "aw-switch"}><b /></i>
          </div>
          <div className="aw-tabs">
            <span className="active">Local</span>
            <span>Remote</span>
            <span>Shop</span>
          </div>
          <div className="aw-status-list">
            <div className="aw-row">
              <i className={`aw-dot ${routeTone}`} />
              <span>Routing</span>
              <em>{currentMap ? "已设定" : "未设定"}</em>
              <button type="button" className="aw-mini">清除路线</button>
            </div>
            <div className="aw-row">
              <i className={`aw-dot ${locTone}`} />
              <span>Localization</span>
              <em>{connected ? "已初始化" : "未初始化"}</em>
              <button type="button" className="aw-mini">GNSS 初始化</button>
            </div>
            <div className="aw-row">
              <i className={`aw-dot ${motionTone}`} />
              <span>Motion</span>
              <em>{motionState}</em>
              <button type="button" className="aw-mini">{autopilot ? "停止" : "启动"}</button>
            </div>
            <div className="aw-row muted">
              <i className="aw-dot idle" />
              <span>AI 闭环</span>
              <em>{aiLoop?.enabled ? `${aiLoop.last_latency_ms ?? "--"} ms` : "未运行"}</em>
            </div>
            <div className="aw-row muted">
              <i className="aw-dot idle" />
              <span>阶段</span>
              <em>{phase || "--"}</em>
            </div>
          </div>
          <div className="aw-velocity">
            <span>速度上限</span>
            <input type="range" min="0" max="100" defaultValue="30" disabled={!connected} />
            <em>{speed} km/h</em>
          </div>
          <button type="button" className={emergencyStop ? "aw-emergency active" : "aw-emergency"} disabled={!connected}>
            紧急停车
          </button>
        </div>
      )}
    </div>)
  );
}

// A visual of the current control input, not a measured steering-wheel angle.
function SteeringGauge({ steer, source = "local", retained = false }) {
  const angle = steeringDisplayAngle(steer);
  const actual = source === "carla_vehicle_control";
  const label = actual ? retained ? "仿真引擎 控制 · 延迟" : "仿真引擎 转向控制" : "本地控制示意";
  return (
    engineUi(<figure className="steering-instrument" data-steering-source={actual ? source : "local"} data-steering-retained={retained}
      title={`${actual ? "当前自车 仿真引擎 VehicleControl.steer 回读" : "本地转向滑杆输入，不代表引擎已执行"}；±1映射为示意±135°，非实测方向盘机械角。正值顺时针对应右转。`}>
      <svg className="steering-gauge" viewBox="0 0 160 160" role="img" aria-label="三辐方向盘转向示意">
        <defs>
          <linearGradient id="steering-leather" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#42474c" /><stop offset=".24" stopColor="#15191e" /><stop offset=".65" stopColor="#090c11" /><stop offset="1" stopColor="#34393f" /></linearGradient>
          <linearGradient id="steering-metal" x1="0" y1="0" x2=".85" y2="1"><stop offset="0" stopColor="#e2e7e9" /><stop offset=".32" stopColor="#939da4" /><stop offset=".52" stopColor="#49535d" /><stop offset=".8" stopColor="#c6cdd0" /><stop offset="1" stopColor="#69747e" /></linearGradient>
          <radialGradient id="steering-hub" cx=".4" cy=".25" r=".8"><stop offset="0" stopColor="#3b4149" /><stop offset="1" stopColor="#10151b" /></radialGradient>
        </defs>
        <ellipse cx="80" cy="83" rx="74" ry="73" fill="#05090e" fillOpacity=".55" />
        <g className="steering-wheel-rotation" style={{ transform: `rotate(${angle}deg)` }} data-steering-input={steer ?? ""} data-steering-angle={angle}>
          <circle cx="80" cy="80" r="60" fill="none" stroke="#070a0e" strokeWidth="24" />
          <circle cx="80" cy="80" r="60" fill="none" stroke="url(#steering-leather)" strokeWidth="20" />
          <circle cx="80" cy="80" r="69" fill="none" stroke="#6e747c" strokeOpacity=".36" strokeWidth="1" />
          <circle cx="80" cy="80" r="51.5" fill="none" stroke="#80858a" strokeOpacity=".45" strokeWidth=".8" strokeDasharray="1.2 3.8" />
          <path d="M22 62 L62 70 L66 89 L21 82 Z M138 62 L98 70 L94 89 L139 82 Z M65 98 L95 98 L91 140 L69 140 Z" fill="url(#steering-metal)" stroke="#10151c" strokeWidth="2" strokeLinejoin="round" />
          <path d="M28 67 L58 73 L59 80 L28 76 Z M132 67 L102 73 L101 80 L132 76 Z" fill="#151c24" stroke="#424d58" strokeWidth=".6" />
          <path d="M73 107 L87 107 L85 132 L75 132 Z" fill="#17212a" stroke="#404b56" strokeWidth=".8" />
          <rect x="35" y="71" width="12" height="2" rx="1" fill="#7c8791" /><circle cx="117" cy="73" r="2.1" fill="#7c8791" />
          <path d="M56 61 Q80 50 104 61 L105 88 Q100 105 80 109 Q60 105 55 88 Z" fill="url(#steering-hub)" stroke="#454d57" strokeWidth="1.2" />
          <path d="M63 65 Q80 59 97 65" fill="none" stroke="#7a828a" strokeOpacity=".3" strokeWidth="1" />
          <circle cx="80" cy="79" r="9" fill="#18232e" stroke="#727e88" strokeWidth="1" />
          <path d="M75 83 L80 74 L85 83 M77 80 L83 80" fill="none" stroke="#c2cbd2" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
          <text x="80" y="98" textAnchor="middle" fill="#757f89" fontSize="4.5" letterSpacing="1">AIRBAG</text>
          <path d="M76 10 L84 10 L83 22 L77 22 Z" fill="#69c5e8" fillOpacity=".8" />
        </g>
      </svg>
      <figcaption><strong>方向盘示意</strong><span>{label}</span></figcaption>
    </figure>)
  );
}

function DrivingHud({ status, statusObservedAtMs, telemetry, connected, parentId, worldId, steer }) {
  const localStatusReceivedAtMs = useMemo(() => performance.now(), [status]);
  const statusReceivedAtMs = typeof statusObservedAtMs === "number" && Number.isFinite(statusObservedAtMs)
    ? statusObservedAtMs : localStatusReceivedAtMs;
  const telemetryReceivedAtMs = useMemo(() => performance.now(), [telemetry]);
  const latest = useRef(null);
  latest.current = { status, telemetry, connected, parentId, worldId, statusReceivedAtMs, telemetryReceivedAtMs };
  const [metrics, setMetrics] = useState(() => drivingMetrics(status, {
    connected, telemetry, parentId, now: performance.now(), statusReceivedAtMs, telemetryReceivedAtMs
  }));
  useEffect(() => {
    const retained = new RetainedDrivingMetrics();
    const update = () => {
      const current = latest.current;
      const now = performance.now();
      const actual = drivingMetrics(current.status, { ...current, now });
      const next = retained.update(actual, { ...current, now,
        imuId: current.telemetry?.sensors?.imu?.sensor_id, imuGeneration: current.telemetry?.sensors?.imu?.generation });
      setMetrics(previous => {
        return ['worldFresh', 'imuFresh', 'speedKmh', 'yawDegrees', 'longitudinalAccelerationMps2', 'displayStatus', 'steeringInput', 'steeringRetained']
          .some(key => next[key] !== previous[key]) ? next : previous;
      });
    };
    update();
    const timer = window.setInterval(update, 100);
    return () => window.clearInterval(timer);
  }, []);
  return engineUi(<div className="driving-hud" aria-label="车辆驾驶指标">
    <div className="hud-gauge"><SteeringGauge steer={metrics.steeringInput ?? steer}
      source={metrics.steeringInput !== null && metrics.steeringInput !== undefined ? "carla_vehicle_control" : "local"}
      retained={metrics.steeringRetained ?? false} /></div>
    <dl className="hud-vehicle-metrics">
      <div data-driving-metric="speed"><dt>速度</dt><dd>{formatDrivingValue(metrics.speedKmh)}<small>km/h</small></dd></div>
      <div data-driving-metric="acceleration" title="仿真引擎 IMU 原始 x 分量，车辆纵向加速度"><dt>加速度 <em>纵向</em></dt><dd>{formatDrivingValue(metrics.longitudinalAccelerationMps2, 2)}<small>m/s²</small></dd></div>
      <div data-driving-metric="heading" title="仿真引擎 自车 rotation.yaw，车身航向角"><dt>车角度 <em>航向角</em></dt><dd>{formatDrivingValue(metrics.yawDegrees)}<small>°</small></dd></div>
    </dl>
    {metrics.displayStatus && <div className="driving-retained-status" role="status">{metrics.displayStatus}</div>}
  </div>);
}

function App() {
  const [status, setStatus] = useState(null);
  const [sensorFeed, setSensorFeed] = useState(null);
  const [detectionImageReady, setDetectionImageReady] = useState(false);
  const [logs, setLogs] = useState(["网页仿真舱已就绪"]);
  const [wsState, setWsState] = useState("连接中");
  const [activePanel, setActivePanel] = useState("runtime");
  const [panelOpen, setPanelOpen] = useState(false);
  const [throttle, setThrottle] = useState(0);
  const [steer, setSteer] = useState(0);
  const [brake, setBrake] = useState(0);
  const [weather, setWeather] = useState("ClearNoon");
  const [selectedMap, setSelectedMap] = useState("Town10HD_Opt");
  const [cameraKey, setCameraKey] = useState(Date.now());
  const [leftWidth, setLeftWidth] = useState(55);
  const [streamPreset, setStreamPreset] = useState("balanced");
  const [platform, setPlatform] = useState(null);
  const [runtimeBusy, setRuntimeBusy] = useState(false);
  const [ai, setAi] = useState({ name: "Planner API", mode: "online", protocol: "REST", endpoint: "http://127.0.0.1:9000/infer", enabled: true });
  const [aiLoop, setAiLoop] = useState({ endpoint: "http://127.0.0.1:9000/infer", protocol: "REST", hz: 5, enabled: true });
  const [sensor, setSensor] = useState({ sensor_type: "camera", enabled: true, noise: 0, dropout: 0, fault: "none", range: 80, fps: 10 });
  const [deviceConfig, setDeviceConfig] = useState({
    name: "前向感知智能设备",
    type: "前向感知设备",
    protocol: "REST",
    endpoint: "http://127.0.0.1:9000/detect",
    input: "摄像头视频 + 目标真值",
    output: "目标类别、距离、置信度"
  });
  const [vehicleInterface, setVehicleInterface] = useState({
    ac: "关闭",
    temperature: 22,
    window: "关闭",
    light: "自动",
    wiper: "关闭",
    gear: "P",
    command: "打开空调并设置22度"
  });
  const [task, setTask] = useState({
    name: "前方50米行人感知安全测试",
    scenario: "城市道路行人横穿",
    batch_count: 1,
    deviceType: "前向感知设备",
    assertion: "1秒内识别行人；距离误差≤3米；不得漏检",
    description: "在被测车前方50米布置行人，验证感知设备的目标检测、距离估计和响应延迟。"
  });
  const [scenario, setScenario] = useState({
    name: "自定义道路测试场景",
    map_name: "Town10HD_Opt",
    weather: "ClearNoon",
    vehicles: 1,
    friction: 0.8,
    notes: "从网页保存"
  });
  const [editorEntities, setEditorEntities] = useState([]);
  const [selectedEntityId, setSelectedEntityId] = useState(null);
  const [modelAssetForm, setModelAssetForm] = useState({ entity_type: "pedestrian", name: "自定义行人", blueprint_id: "" });
  const wsRef = useRef(null);
  const autoConnectRef = useRef(false);
  const statusReceivedRef = useRef(false);
  const latestStatusRef = useRef(null);
  const connectPromiseRef = useRef(null);
  const draggingLibraryModelRef = useRef(false);
  const addLog = (line) => setLogs((items) => [displayEngineText(line), ...items].slice(0, 12));
  const applyStatus = (data) => {
    const receivedAtMs = performance.now();
    setSensorFeed(current => mergeSensorChannel(current, data, { receivedAtMs }));
    if (typeof data?.connected === "boolean") {
      statusReceivedRef.current = true;
      latestStatusRef.current = data;
    }
    setStatus(data);
    setPlatform(data?.platform || null);
    if (data?.current_map) setSelectedMap(data.current_map);
    const completedEntityOperations = [
      data?.operation,
      ...(data?.operation_queue?.history || [])
    ].filter((operation) => operation?.name === "scenario-entity" && operation?.result?.actors?.length);
    if (completedEntityOperations.length) {
      setEditorEntities((items) => items.map((item) => {
        if (!item.pending_operation_id || item.actor_ids?.length) return item;
        const matchedOperation = completedEntityOperations.find((operation) => operation.id === item.pending_operation_id);
        const actors = matchedOperation?.result?.actors?.filter((actor) => actor.ok && actor.id) || [];
        return actors.length ? { ...item, actor_ids: actors.map((actor) => actor.id), actor_types: actors.map((actor) => actor.type), sync_status: "已生成" } : item;
      }));
    }
  };
  const beginSplitDrag = (event) => {
    event.preventDefault();
    const container = event.currentTarget.parentElement;
    if (!container) return;
    const onMove = (moveEvent) => {
      const rect = container.getBoundingClientRect();
      const pct = ((moveEvent.clientX - rect.left) / rect.width) * 100;
      setLeftWidth(Math.max(30, Math.min(75, pct)));
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };
  const refresh = async () => {
    try {
      const data = await request("/status");
      applyStatus(data);
    } catch (error) {
      setStatus({ connected: false, last_error: String(error), maps: [] });
    }
  };
  useEffect(() => {
    let closedByEffect = false;
    let retryTimer = 0;
    const connectSocket = () => {
      const socket = new WebSocket(WS_URL);
      wsRef.current = socket;
      setWsState("连接中");
      socket.onopen = () => setWsState("已连接");
      socket.onmessage = (event) => {
        try {
          const message = normalizeDeliveredMessage(JSON.parse(event.data));
          if ((message.type === "state" || message.type === "hello") && message.status) {
            applyStatus(message.status);
          }
          if (message.type === "sensor_telemetry") {
            const receivedAtMs = performance.now();
            setSensorFeed(current => mergeSensorChannel(current, message, { receivedAtMs }));
          }
          if (message.type === "control_ack" && message.result && !message.result.ok) {
            addLog(`控制失败：${displayError(message.result.error)}`);
          }
        } catch (error) {
          addLog(`实时通道消息解析失败：${displayError(error)}`);
        }
      };
      socket.onerror = () => setWsState("异常");
      socket.onclose = () => {
        if (closedByEffect) return;
        setWsState("重连中");
        retryTimer = window.setTimeout(connectSocket, 1200);
      };
    };
    connectSocket();
    refresh();
    return () => {
      closedByEffect = true;
      window.clearTimeout(retryTimer);
      wsRef.current?.close();
    };
  }, []);
  const buildCurrentScenarioPayload = (name = scenario.name, entities = editorEntities) => ({
    name,
    map_name: scenario.map_name || selectedMap,
    weather: scenario.weather || weather,
    friction: Number(scenario.friction),
    ego_filter: "vehicle.tesla.model3",
    autopilot: false,
    entities: buildScenarioEntitiesFromEditor(entities)
  });
  const submitScenarioPayload = async (payload, messagePrefix = "场景") => {
    const result = await request("/scenario/run", { method: "POST", body: JSON.stringify(payload) });
    addLog(result.accepted ? `${messagePrefix}已加入队列：${result.operation?.detail}` : `${messagePrefix}提交失败：${displayError(result.error || result.message)}`);
    setCameraKey(Date.now());
    refresh();
    setTimeout(refresh, 1500);
    setTimeout(() => setCameraKey(Date.now()), 1800);
    return result;
  };
  const connect = async () => {
    if (connectPromiseRef.current) return connectPromiseRef.current;
    if (latestStatusRef.current?.connected) {
      addLog("仿真引擎 已连接，保留当前地图、车辆和场景");
      return;
    }
    // Connecting must never execute a scene draft or respawn ego. Only the
    // explicit scenario action below may rebuild the world/participants.
    const pending = (async () => {
      try {
        const result = await request("/connect", { method: "POST" });
        addLog(result.accepted ? "已提交后台连接任务，保留当前场景" : result.connected ? "已连接 仿真引擎，保留当前场景" : `连接任务未提交：${displayError(result.message || result.last_error || result.error || "未知错误")}`);
        if (result.accepted || result.connected) setCameraKey(Date.now());
        await refresh();
        return result;
      } catch (error) {
        addLog(`连接失败：${displayError(error)}`);
        return null;
      } finally {
        connectPromiseRef.current = null;
      }
    })();
    connectPromiseRef.current = pending;
    return pending;
  };
  useEffect(() => {
    // Wait for a real initial HTTP/WS status; initial null is not disconnected.
    if (!statusReceivedRef.current || autoConnectRef.current) return;
    if (!connectionObservation(status).canAutoConnect && !status?.connected) return;
    if (status?.connected) { autoConnectRef.current = true; return; }
    if (["queued", "running"].includes(status?.operation?.status)) return;
    autoConnectRef.current = true;
    addLog("页面正在连接现有 仿真引擎 世界，保留当前地图与场景");
    void connect();
  }, [status?.connected, status?.operation, status?.status_freshness]);
  const runtimeAction = async (action) => {
    setRuntimeBusy(true);
    addLog(`${action === "start" ? "正在启动" : action === "stop" ? "正在停止" : "正在重启"} 仿真引擎 后台服务...`);
    try {
      const result = await request(`/runtime/${action}`, { method: "POST" });
      addLog(result.ok ? result.message || "运行服务操作完成" : `运行服务操作失败：${displayError(result.error)}`);
      setCameraKey(Date.now());
      setTimeout(refresh, action === "stop" ? 900 : 4500);
    } catch (error) {
      addLog(`运行服务操作失败：${displayError(error)}`);
    } finally {
      setRuntimeBusy(false);
      refresh();
    }
  };
  const createRoadDemo = async () => {
    addLog("正在提交标准道路测试场景...");
    const result = await request("/scenario/run", {
      method: "POST",
      body: JSON.stringify({
        name: "标准道路测试场景",
        map_name: selectedMap,
        weather,
        friction: 0.8,
        ego_filter: "vehicle.tesla.model3",
        autopilot: false,
        entities: buildScenarioEntitiesFromEditor([
          createEditorEntity("pedestrian", 1),
          createEditorEntity("obstacle", 1),
          createEditorEntity("traffic_sign", 1),
          createEditorEntity("traffic_light", 1),
          createEditorEntity("npc_vehicle", 1)
        ])
      })
    });
    addLog(result.accepted ? `标准道路测试场景已加入队列：${result.operation?.detail}` : `道路测试场景提交失败：${displayError(result.error || result.message)}`);
    setCameraKey(Date.now());
    refresh();
  };
  const runParameterizedScenario = async () => {
    const payload = buildCurrentScenarioPayload();
    addLog(`正在把场景「${scenario.name}」加入执行队列...`);
    await submitScenarioPayload(payload, "场景");
  };
  const submitSingleScenarioEntity = async (entity) => {
    const payload = buildScenarioEntitiesFromEditor([entity])[0];
    const result = await request("/scenario/entity", { method: "POST", body: JSON.stringify(payload) });
    addLog(result.accepted ? `真实${entityTypeLabels[entity.entity_type] || entity.entity_type}已加入生成队列：${result.operation?.detail}` : `真实实体生成失败：${displayError(result.error || result.message)}`);
    if (result.operation?.id) {
      setEditorEntities((items) => items.map((item) => (item.id === entity.id ? { ...item, pending_operation_id: result.operation.id, sync_status: "生成中" } : item)));
    }
    refresh();
    setTimeout(refresh, 900);
    setTimeout(refresh, 1800);
    return result;
  };
  const dropModelToScene = async (entityType, position = {}) => {
    const entity = { ...createEditorEntity(entityType, editorEntities.length + 1), ...position };
    const nextEntities = [...editorEntities, entity];
    setEditorEntities(nextEntities);
    setSelectedEntityId(entity.id);
    setActivePanel("scene");
    setPanelOpen(true);
    addLog(`正在生成真实${entityTypeLabels[entityType] || entityType}：前方 ${entity.distance_ahead}m，横向 ${entity.lateral_offset}m`);
    await submitSingleScenarioEntity(entity);
  };
  const updateEditorEntity = (id, patch) => {
    setEditorEntities((items) => items.map((item) => (item.id === id ? { ...item, ...patch } : item)));
  };
  const removeSelectedEntity = async () => {
    if (!selectedEntityId) return;
    const selected = editorEntities.find((item) => item.id === selectedEntityId);
    const actorIds = selected?.actor_ids || [];
    if (actorIds.length) {
      for (const actorId of actorIds) {
        try {
          const result = await request(`/scenario/entity/${actorId}`, { method: "DELETE" });
          addLog(result.accepted ? `真实实体删除已加入队列：actor=${actorId}` : `真实实体删除失败：${displayError(result.error || result.message)}`);
        } catch (error) {
          addLog(`真实实体删除失败：actor=${actorId}，${displayError(error)}`);
        }
      }
    } else {
      addLog(selected?.sync_status === "生成中" ? "实体仍在生成队列中，已先从页面移除；若后台已生成，请稍后在 仿真引擎 中清理场景。" : "该实体还没有绑定 仿真引擎 actor id，仅从页面移除。");
    }
    setEditorEntities((items) => items.filter((item) => item.id !== selectedEntityId));
    setSelectedEntityId(null);
    setTimeout(refresh, 800);
  };
  const uploadEntityModelAsset = async (file) => {
    if (!file) return;
    const params = new URLSearchParams({
      entity_type: modelAssetForm.entity_type,
      name: modelAssetForm.name || file.name,
      blueprint_id: modelAssetForm.blueprint_id || ""
    });
    const response = await fetch(`${API}/assets/entity-model?${params.toString()}`, {
      method: "POST",
      headers: {
        "Content-Type": "application/octet-stream",
        "X-File-Name": encodeURIComponent(file.name)
      },
      body: file
    });
    const result = await response.json();
    addLog(result.ok ? `实体模型已上传：${entityTypeLabels[result.asset.entity_type] || result.asset.entity_type} / ${result.asset.name}` : `实体模型上传失败：${displayError(result.error)}`);
    refresh();
  };
  const sendControl = async (next = {}) => {
    const payload = { throttle, steer, brake, reverse: false, hand_brake: false, ...next };
    const socket = wsRef.current;
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: "control", payload }));
      addLog(`控制已通过实时通道发送 油门=${payload.throttle.toFixed(2)} 转向=${payload.steer.toFixed(2)} 制动=${payload.brake.toFixed(2)}`);
      return;
    }
    const result = await request("/control", { method: "POST", body: JSON.stringify(payload) });
    addLog(result.ok ? `控制已发送 油门=${payload.throttle.toFixed(2)} 转向=${payload.steer.toFixed(2)} 制动=${payload.brake.toFixed(2)}` : `控制失败：${displayError(result.error)}`);
    refresh();
  };
  const reset = async () => {
    const result = await request("/reset", { method: "POST" });
    addLog(result.ok ? "场景已重置" : `重置失败：${displayError(result.error)}`);
    setCameraKey(Date.now());
    refresh();
  };
  const setStream = async (preset) => {
    setStreamPreset(preset);
    const result = await request("/stream", { method: "POST", body: JSON.stringify({ preset }) });
    addLog(result.ok ? `视频流模式：${streamLabels[preset] || preset}` : `视频流设置失败：${displayError(result.error)}`);
    setCameraKey(Date.now());
    refresh();
  };
  const saveAi = async () => {
    const payload = {
      name: deviceConfig.name,
      mode: "online",
      protocol: deviceConfig.protocol,
      endpoint: deviceConfig.endpoint,
      enabled: true
    };
    setAi({ ...ai, ...payload });
    const result = await request("/ai", { method: "POST", body: JSON.stringify(payload) });
    addLog(result.ok ? `被测设备接口已保存：${deviceConfig.type} / ${deviceConfig.protocol}` : `设备接口保存失败：${displayError(result.error)}`);
    refresh();
  };
  const startAiLoop = async () => {
    const result = await request("/ai/loop/start", { method: "POST", body: JSON.stringify(aiLoop) });
    addLog(result.ok ? `AI 闭环已启动：${aiLoop.hz}Hz` : `AI 闭环启动失败：${displayError(result.error)}`);
    refresh();
  };
  const stopAiLoop = async () => {
    const result = await request("/ai/loop/stop", { method: "POST" });
    addLog(result.ok ? "AI 闭环已停止" : `AI 闭环停止失败：${displayError(result.error)}`);
    refresh();
  };
  const saveSensor = async () => {
    const result = await request("/sensor", { method: "POST", body: JSON.stringify(sensor) });
    addLog(result.ok ? `传感器已配置：${sensorLabels[sensor.sensor_type] || sensor.sensor_type}` : `传感器配置失败：${displayError(result.error)}`);
    refresh();
  };
  const applyTestTemplate = (key) => {
    const template = testTemplates[key];
    if (!template) return;
    setTask({ ...task, ...template });
    setDeviceConfig({ ...deviceConfig, type: template.deviceType });
    if (key === "perception") {
      setEditorEntities([
        { ...createEditorEntity("pedestrian", 1), distance_ahead: 50, lateral_offset: 2.8, label: "50米行人目标" },
        { ...createEditorEntity("obstacle", 1), distance_ahead: 35, lateral_offset: -0.8, label: "前方障碍物" },
        createEditorEntity("traffic_sign", 1)
      ]);
      setSensor({ ...sensor, sensor_type: "camera", enabled: true, fault: "none", range: 80, fps: 15 });
    }
    if (key === "voiceCabin") {
      setVehicleInterface({ ...vehicleInterface, command: "打开空调并设置22度", ac: "关闭", temperature: 22 });
    }
    if (key === "voiceDrive") {
      setVehicleInterface({ ...vehicleInterface, command: "车辆前进10米后停止", gear: "D" });
    }
    addLog(`已套用测试模板：${template.name}`);
  };
  const executeSafetyTest = async () => {
    addLog(`正在编排测试任务：${task.name}`);
    await submitScenarioPayload(buildCurrentScenarioPayload(task.scenario || task.name), "测试场景");
    const result = await request("/task", {
      method: "POST",
      body: JSON.stringify({
        name: task.name,
        scenario: task.scenario || scenario.name,
        batch_count: Number(task.batch_count || 1),
        description: `${task.description}\n设备：${deviceConfig.type} ${deviceConfig.protocol} ${deviceConfig.endpoint}\n判定：${task.assertion}`
      })
    });
    addLog(result.ok ? `测试任务已创建并等待执行：${task.name}` : `测试任务创建失败：${displayError(result.error)}`);
    refresh();
  };
  const applyVehicleCommand = () => {
    const command = vehicleInterface.command;
    let next = { ...vehicleInterface };
    if (command.includes("空调")) next = { ...next, ac: "开启" };
    const temperatureMatch = command.match(/(\d{2})\s*度/);
    if (temperatureMatch) next = { ...next, temperature: Number(temperatureMatch[1]) };
    if (command.includes("车窗")) next = { ...next, window: command.includes("打开") ? "打开" : "关闭" };
    if (command.includes("前进")) next = { ...next, gear: "D" };
    setVehicleInterface(next);
    addLog(`虚拟车辆执行器已接收命令：${command}`);
  };
  const saveScenario = async () => {
    const result = await request("/scenario", { method: "POST", body: JSON.stringify(scenario) });
    addLog(result.ok ? `场景模板已保存：${scenario.name}` : `场景模板保存失败：${displayError(result.error)}`);
    refresh();
  };
  const createTask = async () => {
    const result = await request("/task", { method: "POST", body: JSON.stringify(task) });
    addLog(result.ok ? `测试任务已创建：${task.name}` : `测试任务创建失败：${displayError(result.error)}`);
    refresh();
  };
  const maps = useMemo(() => status?.maps || [], [status]);
  const runtime = status?.runtime || {};
  const runtimeText = runtime.running ? (runtime.rpc_port_open ? (status?.connected ? "运行中" : "待连接") : "启动中") : "已停止";
  const operation = status?.operation;
  const queue = status?.operation_queue || {};
  const waitingOperations = queue.waiting || [];
  const recentOperations = queue.history || [];
  const aiLoopState = status?.ai_loop || platform?.ai_loop || {};
  const selectedEntity = editorEntities.find((item) => item.id === selectedEntityId) || editorEntities[0];
  const entityModelAssets = platform?.entity_model_assets || [];
  const selectedEntityAssets = selectedEntity ? entityModelAssets.filter((asset) => asset.entity_type === selectedEntity.entity_type) : [];
  const phaseText = status?.phase || simulationHint(status).title;
  const egoSpeed = status?.ego ? status.ego.speed_kmh : null;
  const sensorConnected = wsState === "已连接" && (sensorFeed?.session?.active ?? status?.connected) === true;
  const currentParentId = sensorFeed?.session?.ego_id ?? status?.ego?.id ?? null;
  const hasVehicleChannel = sensorFeed !== null && Object.hasOwn(sensorFeed, "vehicle");

  return (
    engineUi(<main className="app">
      <header className="topbar">
        <div className="topbar-brand">
          <Car size={18} />
          <strong>AI-STAR 三维仿真舱</strong>
          <span>驾驶视图 · 点云视图</span>
        </div>
        <div className="topbar-status">
          <ConnectionBadge status={status} health={sensorFeed?.engineHealth}
            worldId={sensorFeed?.session?.world_id ?? status?.world_id ?? null}
            healthReceivedAtMs={sensorFeed?.engineHealthReceivedAtMs} channelConnected={wsState === "已连接"} />
        </div>
      </header>
      <div className="dual-stage" style={{ "--left-w": `${leftWidth}%` }}>
        <section className="screen left-screen" aria-label="驾驶画面">
          <SimulationStage
            connected={status?.connected}
            status={status}
            selectedMap={selectedMap}
            cameraKey={cameraKey}
            cameraEnabled={!detectionImageReady}
            editableEntities={editorEntities}
            selectedEntityId={selectedEntity?.id}
            sceneEditing={panelOpen && activePanel === "scene"}
            onSelectEntity={setSelectedEntityId}
            onMoveEntity={(id, position) => updateEditorEntity(id, position)}
            onDropModel={dropModelToScene}
          />
          <DrivingDetectionView detection={sensorFeed?.detection}
            connected={sensorConnected}
            worldId={sensorFeed?.session?.world_id ?? status?.world_id ?? null}
            cameraId={sensorFeed?.session?.camera_id ?? status?.camera_geometry?.camera_id ?? null}
            parentId={currentParentId}
            onAvailabilityChange={setDetectionImageReady} />
          <DrivingHud status={hasVehicleChannel ? sensorFeed.vehicle : status}
            statusObservedAtMs={hasVehicleChannel ? sensorFeed.vehicleReceivedAtMs : undefined}
            telemetry={sensorFeed?.telemetry ?? status?.sensor_telemetry}
            connected={sensorConnected} parentId={currentParentId} worldId={sensorFeed?.session?.world_id ?? status?.world_id}
            steer={steer} />
        </section>
        <div className="splitter" role="separator" aria-label="调整左右屏比例" onPointerDown={beginSplitDrag}>
          <i />
        </div>
        <section className="screen right-screen" aria-label="激光雷达三维点云">
          <RvizView
            connected={status?.connected}
            actors={status?.actors || []}
            ego={status?.ego || null}
            autopilot={status?.autopilot_enabled}
            speedKmh={egoSpeed}
            emergencyStop={status?.safety?.emergency_stop}
            aiLoop={aiLoopState}
            currentMap={status?.current_map}
            cameraGeometry={status?.camera_geometry}
            phase={phaseText}
          />
        </section>
      </div>
      <SensorTelemetryPanel telemetry={sensorFeed?.telemetry ?? status?.sensor_telemetry}
        detection={sensorFeed?.detection} connected={sensorConnected}
        sourceKey={sensorFeed?.session?.world_id != null || status?.world_id != null
          ? `${sensorFeed?.session?.world_id ?? status?.world_id}:${currentParentId ?? ""}` : null}
        currentMap={status?.current_map} />
      <button
        className={panelOpen ? "menu-toggle active" : "menu-toggle"}
        title={panelOpen ? "收起功能菜单" : "展开功能菜单"}
        onClick={() => setPanelOpen((value) => !value)}
      >
        {panelOpen ? <X size={20} /> : <Menu size={20} />}
        <span>功能</span>
      </button>
      <aside className={panelOpen ? "control-panel open" : "control-panel"} aria-hidden={!panelOpen}>
        <button className="panel-close" title="收起功能菜单" onClick={() => setPanelOpen(false)}><X size={18} /></button>
        <div className="panel-tabs">
          {panelTabs.map(({ key, label, icon: Icon }) => (
            <button key={key} className={activePanel === key ? "active" : ""} onClick={() => setActivePanel(key)}><Icon size={15} /><span>{label}</span></button>
          ))}
        </div>
        {activePanel === "runtime" && (
          <section className="panel-page">
            <h2><Shield size={17} /> 测试总览</h2>
            <div className="test-summary-card">
              <strong>{task.name}</strong>
              <span>{task.description}</span>
              <em>{task.assertion}</em>
            </div>
            <div className="button-grid template-grid">
              <button onClick={() => applyTestTemplate("perception")}><Radar size={16} /> 50米行人感知</button>
              <button onClick={() => applyTestTemplate("voiceCabin")}><Bot size={16} /> 语音控制空调</button>
              <button onClick={() => applyTestTemplate("voiceDrive")}><Car size={16} /> 语音控制行驶</button>
              <button className="primary" onClick={executeSafetyTest}><Play size={16} /> 执行安全测试</button>
            </div>
            <div className={runtime.running ? "runtime-card online" : "runtime-card offline"}>
              <div><span>仿真引擎 服务</span><strong>{runtimeText}</strong></div>
              <div><span>被测设备</span><strong>{deviceConfig.type}</strong></div>
              <div><span>闭环状态</span><strong>{aiLoopState.enabled ? "运行中" : "未运行"}</strong></div>
              <div><span>当前阶段</span><strong>{phaseText}</strong></div>
            </div>
            <div className="button-grid">
              <button className="primary" disabled={runtimeBusy || runtime.running} onClick={() => runtimeAction("start")}><Power size={16} /> 启动</button>
              <button disabled={runtimeBusy || !runtime.running} onClick={() => runtimeAction("stop")}><Pause size={16} /> 停止</button>
              <button disabled={runtimeBusy} onClick={() => runtimeAction("restart")}><RefreshCw size={16} /> 重启</button>
              <button onClick={connect}><Server size={16} /> 连接</button>
            </div>
            <Field label="视频流质量">
              <select value={status?.stream?.preset || streamPreset} onChange={(event) => setStream(event.target.value)}>
                {["fast", "balanced", "sharp", "ultra", "2k"].map((item) => <option key={item} value={item}>{streamLabels[item]}</option>)}
              </select>
            </Field>
            <div className="stream-meta"><span>{status?.stream?.width || "--"}x{status?.stream?.height || "--"}</span><span>{status?.stream?.fps || "--"} fps</span><span>{Math.round((status?.stream?.frame_bytes || 0) / 1024)} KB/帧</span></div>
            <div className="stream-meta" title="引擎渲染档位由启动配置决定（start_all.bat --render low|medium|high|epic|cinematic），修改后需重启引擎；不影响上面视频流的分辨率。">
              <span>引擎画质</span>
              <span>{status?.runtime?.render
                ? `${renderLabels[status.runtime.render.profile] || status.runtime.render.profile} ${status.runtime.render.quality_level} ${status.runtime.render.width}x${status.runtime.render.height}@${status.runtime.render.fps}`
                : "--"}</span>
            </div>
            <div className="stream-meta realtime-meta"><span>实时状态</span><span>{wsState}</span><span>WebSocket</span></div>
            {status?.safety?.emergency_stop && <p className="error"><AlertTriangle size={14} /> {status.safety.reason || "安全停车已触发"}</p>}
            {operation && <div className="operation-card"><span>后台任务</span><strong>{operation.detail || operation.name}</strong><em>{operation.status}</em></div>}
            <div className="queue-card">
              <div><strong>执行队列</strong><span>{waitingOperations.length} 个等待</span></div>
              <ul>
                {waitingOperations.slice(0, 4).map((item) => <li key={item.id}><span>{item.queue_position}</span>{item.detail || item.name}</li>)}
                {!waitingOperations.length && <li><span>0</span>暂无排队任务</li>}
              </ul>
              {!!recentOperations.length && <small>最近完成：{recentOperations[0].detail || recentOperations[0].name} / {recentOperations[0].status}</small>}
            </div>
            {status?.last_error && <p className="error"><AlertTriangle size={14} /> {displayError(status.last_error)}</p>}
          </section>
        )}
        {activePanel === "scene" && (
          <section className="panel-page">
            <h2><Route size={17} /> 可视化场景编辑器</h2>
            <Field label="仿真地图"><select value={scenario.map_name || selectedMap} onChange={(event) => setScenario({ ...scenario, map_name: event.target.value })}>{(maps.length ? maps : [selectedMap]).map((item) => <option key={item} value={item}>{item}</option>)}</select></Field>
            <Field label="天气预设"><select value={scenario.weather || weather} onChange={(event) => setScenario({ ...scenario, weather: event.target.value })}>{weatherOptions.map((item) => <option key={item} value={item}>{weatherLabels[item] || item}</option>)}</select></Field>
            <Field label="场景名称"><input value={scenario.name} onChange={(e) => setScenario({ ...scenario, name: e.target.value })} /></Field>
            <label className="slider">道路附着系数 <strong>{Number(scenario.friction).toFixed(2)}</strong><input type="range" min="0.1" max="0.9" step="0.05" value={scenario.friction} onChange={(e) => setScenario({ ...scenario, friction: Number(e.target.value) })} /></label>
            <div className="scene-workflow">
              <span>1 选择地图</span>
              <span>2 拖拽模型到前方道路</span>
              <span>3 设置距离/模型</span>
              <span>4 执行测试</span>
            </div>
            <div className="model-library">
              <div className="model-library-head">
                <strong>分类模型库</strong>
                <button disabled={!selectedEntity} onClick={removeSelectedEntity}><X size={15} /> 删除选中</button>
              </div>
              {sceneModelLibrary.map((item) => (
                <button
                  key={item.type}
                  draggable
                  className="model-tile"
                  onDragStart={(event) => {
                    draggingLibraryModelRef.current = true;
                    event.dataTransfer.setData("application/aistar-entity-type", item.type);
                    event.dataTransfer.effectAllowed = "copy";
                  }}
                  onDragEnd={() => {
                    window.setTimeout(() => {
                      draggingLibraryModelRef.current = false;
                    }, 0);
                  }}
                  onClick={() => {
                    if (draggingLibraryModelRef.current) return;
                    dropModelToScene(item.type);
                  }}
                  title="点击立即在 仿真引擎 中生成，也可拖拽到主屏幕道路上指定位置"
                >
                  <span className={`entity-model ${item.type}`} aria-hidden="true"><i /><b /><em /></span>
                  <strong>{item.name}</strong>
                  <small>{item.description}</small>
                </button>
              ))}
            </div>
            <div className="entity-editor">
              <div className="entity-editor-head"><span>实体</span><span>前方距离</span><span>横向偏移</span></div>
              {editorEntities.map((entity) => (
                <button key={entity.id} className={selectedEntity?.id === entity.id ? "entity-list-row active" : "entity-list-row"} onClick={() => setSelectedEntityId(entity.id)}>
                  <span>{entityTypeLabels[entity.entity_type] || entity.entity_type}</span>
                  <strong>{entity.distance_ahead}m</strong>
                  <strong>{entity.actor_ids?.length ? `仿真引擎 ${entity.actor_ids.join(",")}` : (entity.sync_status || `${entity.lateral_offset}m`)}</strong>
                </button>
              ))}
            </div>
            {selectedEntity && (
              <div className="entity-detail-card">
                <h3><Route size={15} /> 选中实体参数</h3>
                <Field label="实体类型"><select value={selectedEntity.entity_type} onChange={(e) => updateEditorEntity(selectedEntity.id, { ...createEditorEntity(e.target.value), id: selectedEntity.id, distance_ahead: selectedEntity.distance_ahead, lateral_offset: selectedEntity.lateral_offset })}>{Object.entries(entityTypeLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></Field>
                <Field label="实体名称"><input value={selectedEntity.label} onChange={(e) => updateEditorEntity(selectedEntity.id, { label: e.target.value })} /></Field>
                <div className="stream-meta"><span>仿真引擎状态</span><span>{selectedEntity.actor_ids?.length ? `已生成 actor=${selectedEntity.actor_ids.join(",")}` : (selectedEntity.sync_status || "未生成")}</span></div>
                <div className="form-grid"><input type="number" value={selectedEntity.distance_ahead} onChange={(e) => updateEditorEntity(selectedEntity.id, { distance_ahead: Number(e.target.value) })} placeholder="前方距离m" /><input type="number" value={selectedEntity.lateral_offset} onChange={(e) => updateEditorEntity(selectedEntity.id, { lateral_offset: Number(e.target.value) })} placeholder="横向偏移m" /></div>
                <div className="form-grid"><input type="number" value={selectedEntity.yaw_offset} onChange={(e) => updateEditorEntity(selectedEntity.id, { yaw_offset: Number(e.target.value) })} placeholder="朝向偏移" /><select value={selectedEntity.behavior} onChange={(e) => updateEditorEntity(selectedEntity.id, { behavior: e.target.value })}><option value="static">静态</option><option value="crossing">横穿</option><option value="autopilot">自动行驶</option><option value="signal">信号控制</option></select></div>
                {modelAssetEntityTypes.includes(selectedEntity.entity_type) && (
                  <Field label="真实模型">
                    <select value={selectedEntity.blueprint_filter || ""} onChange={(e) => updateEditorEntity(selectedEntity.id, { blueprint_filter: e.target.value })}>
                      <option value="">仿真引擎 默认模型</option>
                      {(defaultBlueprintOptions[selectedEntity.entity_type] || []).map((blueprintId) => <option key={blueprintId} value={blueprintId}>{blueprintId}</option>)}
                      {selectedEntityAssets.map((asset) => <option key={asset.id} value={asset.blueprint_id || ""}>{asset.name} {asset.blueprint_id ? `(${asset.blueprint_id})` : "(待打包)"}</option>)}
                    </select>
                  </Field>
                )}
              </div>
            )}
            <div className="asset-upload-card">
              <h3><Video size={15} /> 实体模型资产</h3>
              <div className="form-grid">
                <select value={modelAssetForm.entity_type} onChange={(e) => setModelAssetForm({ ...modelAssetForm, entity_type: e.target.value })}>
                  {modelAssetEntityTypes.map((key) => <option key={key} value={key}>{entityTypeLabels[key]}</option>)}
                </select>
                <input value={modelAssetForm.name} onChange={(e) => setModelAssetForm({ ...modelAssetForm, name: e.target.value })} placeholder="模型名称" />
                <input value={modelAssetForm.blueprint_id} onChange={(e) => setModelAssetForm({ ...modelAssetForm, blueprint_id: e.target.value })} placeholder="仿真引擎 Blueprint ID，可选" />
              </div>
              <input type="file" accept=".fbx,.obj,.glb,.gltf,.uasset,.zip" onChange={(e) => uploadEntityModelAsset(e.target.files?.[0])} />
              <small>上传会保存模型文件；要在 仿真引擎 中真实显示自定义外观，需要先打包进 Unreal/仿真引擎 并绑定 Blueprint ID。车辆、行人、障碍物生成时会优先使用这里选择的 Blueprint。</small>
            </div>
            <button className="wide primary" onClick={runParameterizedScenario}><Route size={16} /> 加入队列并生成场景</button>
            <button className="wide" onClick={createRoadDemo}><Workflow size={16} /> 标准道路场景入队</button>
            <button className="wide" onClick={saveScenario}><Workflow size={16} /> 保存场景模板</button>
          </section>
        )}
        {activePanel === "drive" && (
          <section className="panel-page">
            <h2><Gamepad2 size={17} /> 车辆接口与执行器</h2>
            <Field label="语音/设备控制命令"><input value={vehicleInterface.command} onChange={(e) => setVehicleInterface({ ...vehicleInterface, command: e.target.value })} /></Field>
            <div className="button-grid"><button className="primary" onClick={applyVehicleCommand}><Send size={16} /> 注入命令</button><button onClick={() => setVehicleInterface({ ...vehicleInterface, ac: "关闭", window: "关闭", light: "自动", wiper: "关闭", gear: "P" })}><RefreshCw size={16} /> 复位执行器</button></div>
            <div className="vehicle-io-grid">
              <div><span>空调</span><strong>{vehicleInterface.ac}</strong></div>
              <div><span>温度</span><strong>{vehicleInterface.temperature}度</strong></div>
              <div><span>车窗</span><strong>{vehicleInterface.window}</strong></div>
              <div><span>车灯</span><strong>{vehicleInterface.light}</strong></div>
              <div><span>雨刷</span><strong>{vehicleInterface.wiper}</strong></div>
              <div><span>档位</span><strong>{vehicleInterface.gear}</strong></div>
            </div>
            <h3><Car size={15} /> 虚拟车辆运动控制</h3>
            <label className="slider">油门 <strong>{throttle.toFixed(2)}</strong><input type="range" min="0" max="1" step="0.01" value={throttle} onChange={(e) => setThrottle(Number(e.target.value))} /></label>
            <label className="slider">转向 <strong>{steer.toFixed(2)}</strong><input type="range" min="-1" max="1" step="0.01" value={steer} onChange={(e) => setSteer(Number(e.target.value))} /></label>
            <label className="slider">制动 <strong>{brake.toFixed(2)}</strong><input type="range" min="0" max="1" step="0.01" value={brake} onChange={(e) => setBrake(Number(e.target.value))} /></label>
            <div className="button-grid"><button className="primary" onClick={() => sendControl()}><Send size={16} /> 发送控制</button><button onClick={() => { setThrottle(0); setBrake(1); sendControl({ throttle: 0, brake: 1, steer: 0 }); }}><Pause size={16} /> 急停</button></div>
          </section>
        )}
        {activePanel === "ai" && (
          <section className="panel-page">
            <h2><Bot size={17} /> 被测设备接入</h2>
            <Field label="设备名称"><input value={deviceConfig.name} onChange={(e) => setDeviceConfig({ ...deviceConfig, name: e.target.value })} /></Field>
            <Field label="设备类型"><select value={deviceConfig.type} onChange={(e) => setDeviceConfig({ ...deviceConfig, type: e.target.value })}>{["前向感知设备", "语音识别/座舱控制设备", "语音控制驾驶设备", "决策规划算法", "车载AI盒子"].map((item) => <option key={item} value={item}>{item}</option>)}</select></Field>
            <Field label="接入地址"><input value={deviceConfig.endpoint} onChange={(e) => setDeviceConfig({ ...deviceConfig, endpoint: e.target.value })} /></Field>
            <Field label="通信协议"><select value={deviceConfig.protocol} onChange={(e) => setDeviceConfig({ ...deviceConfig, protocol: e.target.value })}>{["REST", "WebSocket", "TCP", "UDP", "ROS", "CAN网关"].map((item) => <option key={item} value={item}>{item}</option>)}</select></Field>
            <div className="device-contract-card">
              <div><span>输入</span><strong>{deviceConfig.input}</strong></div>
              <div><span>输出</span><strong>{deviceConfig.output}</strong></div>
            </div>
            <button className="wide" onClick={saveAi}>保存设备接口</button>
            <h3><Bot size={15} /> AI 闭环运行</h3>
            <Field label="闭环接口"><input value={aiLoop.endpoint} onChange={(e) => setAiLoop({ ...aiLoop, endpoint: e.target.value })} /></Field>
            <div className="form-grid"><select value={aiLoop.protocol} onChange={(e) => setAiLoop({ ...aiLoop, protocol: e.target.value })}>{["REST", "TCP", "UDP", "ROS"].map((item) => <option key={item} value={item}>{item}</option>)}</select><input type="number" min="1" max="20" value={aiLoop.hz} onChange={(e) => setAiLoop({ ...aiLoop, hz: Number(e.target.value) })} /></div>
            <div className="button-grid"><button className="primary" onClick={startAiLoop}><Play size={16} /> 启动闭环</button><button onClick={stopAiLoop}><Pause size={16} /> 停止闭环</button></div>
            <div className="ai-loop-card"><span>闭环状态</span><strong>{aiLoopState.enabled ? "运行中" : "已停止"}</strong><em>{aiLoopState.last_latency_ms ? `${aiLoopState.last_latency_ms} ms` : "暂无延迟"}</em>{aiLoopState.last_error && <small>{displayError(aiLoopState.last_error)}</small>}</div>
          </section>
        )}
        {activePanel === "sensor" && (
          <section className="panel-page">
            <h2><Radar size={17} /> 传感器输出与故障注入</h2>
            <Field label="传感器类型"><select value={sensor.sensor_type} onChange={(e) => setSensor({ ...sensor, sensor_type: e.target.value })}>{["camera", "lidar", "radar", "gnss", "imu"].map((item) => <option key={item} value={item}>{sensorLabels[item]}</option>)}</select></Field>
            <div className="form-grid"><select value={sensor.fault} onChange={(e) => setSensor({ ...sensor, fault: e.target.value })}>{Object.entries(faultLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select><input type="number" step="0.01" value={sensor.noise} onChange={(e) => setSensor({ ...sensor, noise: Number(e.target.value) })} placeholder="噪声" /><input type="number" step="0.01" value={sensor.dropout} onChange={(e) => setSensor({ ...sensor, dropout: Number(e.target.value) })} placeholder="丢帧率" /></div>
            <div className="form-grid"><input type="number" value={sensor.range} onChange={(e) => setSensor({ ...sensor, range: Number(e.target.value) })} placeholder="探测距离" /><input type="number" value={sensor.fps} onChange={(e) => setSensor({ ...sensor, fps: Number(e.target.value) })} placeholder="频率" /><select value={sensor.enabled ? "true" : "false"} onChange={(e) => setSensor({ ...sensor, enabled: e.target.value === "true" })}><option value="true">启用</option><option value="false">禁用</option></select></div>
            <div className="device-contract-card">
              <div><span>输出给设备</span><strong>{sensorLabels[sensor.sensor_type]} / {sensor.range}m / {sensor.fps}Hz</strong></div>
              <div><span>故障工况</span><strong>{faultLabels[sensor.fault] || sensor.fault}</strong></div>
            </div>
            <button className="wide primary" onClick={saveSensor}>应用传感器配置</button>
          </section>
        )}
        {activePanel === "task" && (
          <section className="panel-page">
            <h2><Database size={17} /> 测试任务与报告</h2>
            <Field label="任务名称"><input value={task.name} onChange={(e) => setTask({ ...task, name: e.target.value })} /></Field>
            <Field label="测试场景"><input value={task.scenario} onChange={(e) => setTask({ ...task, scenario: e.target.value })} /></Field>
            <Field label="验收判定"><input value={task.assertion} onChange={(e) => setTask({ ...task, assertion: e.target.value })} /></Field>
            <div className="form-grid"><select value={task.deviceType} onChange={(e) => setTask({ ...task, deviceType: e.target.value })}>{["前向感知设备", "语音识别/座舱控制设备", "语音控制驾驶设备", "决策规划算法"].map((item) => <option key={item} value={item}>{item}</option>)}</select><input type="number" value={task.batch_count} onChange={(e) => setTask({ ...task, batch_count: Number(e.target.value) })} /></div>
            <button className="wide primary" onClick={executeSafetyTest}>编排并执行测试</button>
            <button className="wide" onClick={createTask}>仅创建任务记录</button>
            <div className="button-grid"><a className="link-button" href={`${API}/report.json`} target="_blank">JSON 报告</a><a className="link-button" href={`${API}/report.csv`} target="_blank">CSV 报告</a></div>
            <div className="device-contract-card">
              <div><span>设备接口</span><strong>{deviceConfig.protocol} / {deviceConfig.endpoint}</strong></div>
              <div><span>报告内容</span><strong>输入输出、延迟、识别结果、控制执行、失败原因</strong></div>
            </div>
          </section>
        )}
      </aside>
    </main>)
  );
}

createRoot(document.getElementById("root")).render(<App />);
