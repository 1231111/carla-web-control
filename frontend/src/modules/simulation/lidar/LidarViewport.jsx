import { engineUi } from '../runtime/engineUi.jsx';
import React, { useEffect, useRef, useState } from 'react';
import { LidarScene } from './LidarScene';
import { appendFrame, buildCloud, normalizeFrame, sourceMismatch, STALE_AFTER_MS } from './pointCloud.mjs';
import './lidar.css';

const EMPTY_ACTORS = [];

export default function LidarViewport({ connected, actors = EMPTY_ACTORS, ego = null, currentMap, cameraGeometry = null }) {
  const mountRef = useRef(null), sceneRef = useRef(null), historyRef = useRef([]);
  const settingsRef = useRef({ color: 'height', range: 80 });
  const [color, setColor] = useState('height');
  const [range, setRange] = useState(80);
  const [size, setSize] = useState(1.6);
  const [meta, setMeta] = useState({ count: 0, frame: null, intensity: false });
  const [feed, setFeed] = useState({ state: 'waiting', message: '等待 仿真引擎 点云', received: 0 });
  const [error, setError] = useState('');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [overlayEnabled, setOverlayEnabled] = useState(true);
  const [roadState, setRoadState] = useState('loading');
  const [roadMessage, setRoadMessage] = useState('');
  const [overlayCounts, setOverlayCounts] = useState({ surfaces: 0, crosswalks: 0, actors: 0 });
  const truthEgoRef = useRef(ego);
  const targetPoseRef = useRef('');

  const refreshCloud = () => {
    const cloud = buildCloud(historyRef.current, settingsRef.current.color, settingsRef.current.range, truthEgoRef.current);
    sceneRef.current?.setCloud(cloud);
    sceneRef.current?.setEgoVisible(historyRef.current.length > 0);
    sceneRef.current?.renderer.domElement.setAttribute('data-scan-count', String(historyRef.current.length));
    sceneRef.current?.renderer.domElement.setAttribute('data-scan-frame', String(historyRef.current.at(-1)?.frame ?? ''));
    setMeta({ count: cloud.count, frame: historyRef.current.at(-1)?.frame ?? null, intensity: cloud.hasIntensity, scans: historyRef.current.length });
  };

  useEffect(() => {
    let scene;
    try {
      scene = new LidarScene(mountRef.current, setError);
      sceneRef.current = scene;
    } catch (cause) {
      setError(`三维点云初始化失败：${cause.message || cause}`);
    }
    return () => { scene?.dispose(); sceneRef.current = null; };
  }, []);

  useEffect(() => {
    truthEgoRef.current = ego;
    sceneRef.current?.setActors(connected ? actors : [], ego);
    // Even without a new scan, a newer ego state changes the shared display
    // origin. Reproject the cached capture instead of moving only truth boxes.
    const poseKey = JSON.stringify([ego?.id, ego?.location, ego?.rotation]);
    if (targetPoseRef.current !== poseKey && historyRef.current.length) refreshCloud();
    targetPoseRef.current = poseKey;
    if (sceneRef.current) setOverlayCounts({ ...sceneRef.current.overlay.counts });
  }, [actors, ego, connected]);

  useEffect(() => { sceneRef.current?.setCameraGeometry(cameraGeometry); }, [cameraGeometry]);

  useEffect(() => {
    let stopped = false, timer, controller;
    sceneRef.current?.setRoad(null);
    historyRef.current = []; refreshCloud();
    if (!connected) { setRoadState('offline'); return undefined; }
    setRoadState('loading');
    const pollRoad = async () => {
      controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 15000);
      try {
        const response = await fetch('/api/lidar/road', { signal: controller.signal, cache: 'no-store' });
        if (!response.ok) throw new Error(`地图接口 HTTP ${response.status}`);
        const data = await response.json();
        if (stopped) return;
        const mapName = value => String(value || '').replaceAll('\\', '/').split('/').at(-1);
        if (data.ok && currentMap && data.map && mapName(data.map) !== mapName(currentMap)) {
          sceneRef.current?.setRoad(null); setRoadState('missing'); setRoadMessage('地图来源已改变 · 等待当前地图');
        } else if (data.ok && truthEgoRef.current && data.ego && String(data.ego.id) !== String(truthEgoRef.current.id)) {
          sceneRef.current?.setRoad(null); setRoadState('missing'); setRoadMessage('地图自车锚点已改变 · 等待当前自车');
        } else if (data.ok) {
          sceneRef.current?.setRoad(data);
          sceneRef.current?.overlay.setEgo(truthEgoRef.current || data.ego);
          if (sceneRef.current) setOverlayCounts({ ...sceneRef.current.overlay.counts });
          setRoadState('ready');
          setRoadMessage('');
        } else { sceneRef.current?.setRoad(null); setRoadState('missing'); setRoadMessage(data.error || '地图无数据'); }
      } catch (cause) {
        if (!stopped) { setRoadState('error'); setRoadMessage(cause.name === 'AbortError' ? '地图请求超时' : cause.message); }
      } finally {
        window.clearTimeout(timeout);
        if (!stopped) timer = window.setTimeout(pollRoad, 1500);
      }
    };
    pollRoad();
    return () => { stopped = true; window.clearTimeout(timer); controller?.abort(); };
  }, [connected, currentMap, ego?.id]);

  useEffect(() => {
    let stopped = false, timer, controller;
    let lastFrame = null, lastUpdatedAt = null, lastNewAt = 0;
    historyRef.current = [];
    refreshCloud();
    setFeed({ state: 'waiting', message: connected ? '等待 仿真引擎 LiDAR 数据' : '未连接 仿真引擎', received: 0 });
    if (!connected) return undefined;
    const poll = async () => {
      controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 6000);
      try {
        const response = await fetch('/api/lidar', { signal: controller.signal, cache: 'no-store' });
        if (!response.ok) throw new Error(`点云接口 HTTP ${response.status}`);
        const data = await response.json();
        if (stopped) return;
        if (sourceMismatch(data)) {
          lastNewAt = 0; lastFrame = null; lastUpdatedAt = null;
          historyRef.current = []; refreshCloud();
          setFeed({ state: 'waiting', message: '雷达来源与自车不一致 · 请重新挂载 LiDAR', received: 0 });
          return;
        }
        if (currentMap && (!data.ego || !truthEgoRef.current || String(data.ego.id) !== String(truthEgoRef.current.id))) {
          lastNewAt = 0; lastFrame = null; lastUpdatedAt = null;
          historyRef.current = []; refreshCloud();
          setFeed({ state: 'waiting', message: '当前地图尚无自车 · 等待场景就绪', received: 0 });
          return;
        }
        const frame = normalizeFrame(data);
        if (!frame || frame.points.length === 0) {
          lastNewAt = 0; lastFrame = null; lastUpdatedAt = null;
          historyRef.current = []; refreshCloud();
          setFeed({ state: 'waiting', message: data.error || '传感器暂无有效回波', received: 0 });
          return;
        }
        if (frame.frame !== lastFrame || frame.updatedAt !== lastUpdatedAt) {
          lastNewAt = Date.now(); lastFrame = frame.frame; lastUpdatedAt = frame.updatedAt;
          historyRef.current = appendFrame(historyRef.current, frame);
          refreshCloud();
          setFeed({ state: 'live', message: '仿真引擎 LiDAR · 实时', received: lastNewAt });
        }
      } catch (cause) {
        if (!stopped) setFeed({ state: 'stale', message: cause.name === 'AbortError' ? '点云请求超时' : String(cause.message || cause), received: lastNewAt });
      } finally {
        window.clearTimeout(timeout);
        if (!stopped) timer = window.setTimeout(poll, 100);
      }
    };
    // A frozen frame is stale even when HTTP still succeeds. Keep it visible and labelled.
    const freshness = window.setInterval(() => {
      if (lastNewAt && Date.now() - lastNewAt > STALE_AFTER_MS) {
        setFeed({ state: 'stale', message: '点云未更新 · 保留最后一帧', received: lastNewAt });
      }
    }, 500);
    poll();
    return () => { stopped = true; window.clearTimeout(timer); window.clearInterval(freshness); controller?.abort(); };
  }, [connected, currentMap, ego?.id]);

  const updateColor = value => {
    setColor(value); settingsRef.current.color = value; refreshCloud();
  };
  const updateRange = value => {
    setRange(value); settingsRef.current.range = value; refreshCloud();
  };

  return (
    engineUi(<div className="rviz lidar-3d" data-testid="lidar-3d" data-feed-state={feed.state}>
      <div ref={mountRef} className="lidar-scene" />
      <div className="lidar-heading">
        <div title={`${feed.message} · 数据帧 ${meta.frame ?? '--'}${meta.scans > 1 ? ` · ${meta.scans} 帧短时合并` : ''}`}>
          <strong>LiDAR <span>三维点云</span></strong>
          <small>{meta.count.toLocaleString()} 点 · {range} m · {color === 'height' ? '高度' : color === 'distance' ? '距离' : '强度'}着色</small>
        </div>
      </div>
      {(error || feed.state !== 'live') && (
        <div className={meta.count ? 'lidar-notice' : 'lidar-empty'} role="status">
          <strong>{error || feed.message}</strong>
          {!meta.count && <span>接收真实激光雷达数据后显示三维场景</span>}
        </div>
      )}
      <div className="lidar-toolbar" aria-label="点云显示设置">
        <div className="lidar-presets">
          <button type="button" onClick={() => sceneRef.current?.resetView('pointcloud')}>点云视角</button>
          <button type="button" onClick={() => sceneRef.current?.resetView('top')}>俯视</button>
          <button type="button" disabled={!cameraGeometry} title={cameraGeometry ? '使用实际相机安装位置与视场角' : '尚无当前相机标定参数'} onClick={() => sceneRef.current?.resetView('camera')}>相机视角</button>
        </div>
        <button type="button" className={settingsOpen ? 'lidar-settings-toggle active' : 'lidar-settings-toggle'}
          aria-expanded={settingsOpen} aria-controls="lidar-render-options" onClick={() => setSettingsOpen(value => !value)}>显示设置 <span aria-hidden="true">{settingsOpen ? '⌄' : '⌃'}</span></button>
      </div>
      {settingsOpen && <div className="lidar-render-options" id="lidar-render-options" aria-label="点云高级显示设置">
        <label>着色<select aria-label="点云着色" value={color} onChange={e => updateColor(e.target.value)}>
          <option value="height">高度</option><option value="distance">距离</option>
          <option value="intensity" disabled={!meta.intensity}>回波强度{!meta.intensity ? '（无数据）' : ''}</option>
        </select></label>
        <label>范围<select aria-label="点云范围" value={range} onChange={e => updateRange(Number(e.target.value))}>
          <option value={40}>40 m</option><option value={80}>80 m</option><option value={120}>120 m</option>
        </select></label>
        <label className="lidar-size">点大小<input aria-label="点大小" type="range" min="1" max="4" step="0.2" value={size}
          onChange={e => { const v = Number(e.target.value); setSize(v); sceneRef.current?.setPointSize(v); }} /></label>
        <label className="lidar-overlay-toggle"><input type="checkbox" checked={overlayEnabled} aria-label="地图与参与者叠加"
          onChange={e => { setOverlayEnabled(e.target.checked); sceneRef.current?.setOverlayVisible(e.target.checked); }} />地图 / 参与者</label>
        <small className="lidar-settings-details">{meta.count.toLocaleString()} 点 · 数据帧 {meta.frame ?? '--'}{meta.scans > 1 ? ` · ${meta.scans} 帧短时合并` : ''} · 自车模型示意</small>
        <small className="lidar-settings-details" title={roadMessage}>{overlayEnabled ? `地图 / Actor 真值叠加 · 非感知结果 · ${roadState === 'ready' ? `${overlayCounts.surfaces} 路面 / ${overlayCounts.crosswalks} 斑马线` : roadState === 'error' ? '地图更新失败（保留已有地图）' : roadState === 'missing' ? roadMessage : roadState === 'offline' ? '未连接' : '地图加载中'} · ${overlayCounts.actors} 参与者` : '已关闭地图 / Actor 叠加'} · 建筑为实测点云轮廓</small>
      </div>}
      <div className="lidar-caption">
        <div className="lidar-color-key"><span>{color === 'height' ? '低' : color === 'distance' ? '近' : '弱'}</span><i style={color === 'height' ? { background: 'linear-gradient(90deg,#42616c 0%,#42616c 16%,#00d8ee 32%,#33ff21 58%,#fff007 80%,#ff1506 100%)' } : undefined} /><span>{color === 'height' ? '高' : color === 'distance' ? '远' : '强'}</span></div>
        <span className="lidar-navigation-help" title="左键旋转 · 右键平移 · 滚轮缩放 · 双击复位">拖动旋转 · 滚轮缩放</span>
        <span className="lidar-model-note" title="公开三维SUV素材，用于自车位置和方向示意；外形接近参考图，不是当前车辆精确外观或扫描回波，车顶装备为示意">自车模型示意</span>
        <span className="lidar-truth-status" title={`点云为真实回波；${overlayEnabled ? '地图与参与者为真值辅助，非感知结果' : '地图与参与者辅助已关闭'}；自车三维模型为示意。${roadMessage || ''}`}>{overlayEnabled ? '真值辅助 · 非感知结果' : '仅实测点云'}{roadState === 'error' && overlayEnabled ? ' · 地图更新失败' : ''}</span>
      </div>
    </div>)
  );
}
