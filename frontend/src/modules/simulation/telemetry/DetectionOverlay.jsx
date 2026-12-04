import { engineUi } from '../runtime/engineUi.jsx';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Camera, ChevronDown, ChevronUp } from 'lucide-react';
import { canDrawDetectionFrame, coverBox, normalizeDetection, previewGeometryMatches } from './detection.mjs';
import { formatCount, formatNumber } from './telemetry.mjs';
import './telemetry.css';

// This view owns a detector's exact JPEG frame. It never applies asynchronous
// detector boxes to the independently advancing driving video underneath.
export default function DetectionOverlay({ detection, connected = false, cameraId = null, parentId = null,
    imageUrl = '/api/camera/detection/frame.jpg', defaultExpanded = true }) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [now, setNow] = useState(() => performance.now());
  const receivedAtMs = useMemo(() => performance.now(), [detection]);
  const result = useMemo(() => normalizeDetection(detection, { connected, cameraId, parentId, now, receivedAtMs }),
    [detection, connected, cameraId, parentId, now, receivedAtMs]);
  const [loaded, setLoaded] = useState(null);
  const [imageError, setImageError] = useState('');
  const [size, setSize] = useState({ width: 0, height: 0 });
  const mountRef = useRef(null);
  const previewRef = useRef(null);
  const sourceKey = `${result.cameraId}:${result.parentId}:${result.generation}:${result.frame}`;
  useEffect(() => {
    const timer = window.setInterval(() => setNow(performance.now()), 100);
    return () => window.clearInterval(timer);
  }, []);
  useEffect(() => {
    if (!expanded || !mountRef.current) return undefined;
    const element = mountRef.current;
    const update = () => setSize({ width: element.clientWidth, height: element.clientHeight });
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, [expanded]);
  useEffect(() => {
    setLoaded(null); setImageError('');
    if (!expanded || !result.drawable || !result.previewAvailable || result.previewFrame !== result.frame) return undefined;
    let active = true;
    let blobUrl = null;
    const controller = new AbortController();
    const url = `${imageUrl}${imageUrl.includes('?') ? '&' : '?'}frame=${encodeURIComponent(result.frame)}&camera_id=${encodeURIComponent(result.cameraId)}&generation=${encodeURIComponent(result.generation ?? '')}`;
    const image = new Image();
    previewRef.current = image;
    image.onload = () => {
      if (!active || previewRef.current !== image) return;
      if (!previewGeometryMatches(result, image.naturalWidth, image.naturalHeight)) {
        setImageError('检测图像尺寸与结果不符'); return;
      }
      setLoaded({ key: sourceKey, frame: result.frame, url: blobUrl });
    };
    image.onerror = () => { if (active) setImageError('对应检测帧已释放，等待下一帧'); };
    // Fetch the bounded server frame exactly once. Reusing the API URL as an
    // <img> src after preloading can refetch no-store media after its ring slot
    // has expired. A local Blob URL guarantees image and boxes use that reply.
    fetch(url, { signal: controller.signal, cache: 'no-store' }).then(async response => {
      if (!response.ok) throw new Error(`检测帧 HTTP ${response.status}`);
      const blob = await response.blob();
      if (!active) return;
      blobUrl = URL.createObjectURL(blob);
      image.src = blobUrl;
    }).catch(cause => {
      if (active && cause.name !== 'AbortError') setImageError('对应检测帧已释放，等待下一帧');
    });
    return () => {
      active = false; controller.abort(); image.onload = null; image.onerror = null;
      if (blobUrl !== null) URL.revokeObjectURL(blobUrl);
    };
  }, [sourceKey, expanded, result.drawable, result.previewAvailable, result.previewFrame, result.frame, result.width, result.height, result.previewWidth, result.previewHeight, imageUrl]);

  const drawable = loaded?.key === sourceKey && canDrawDetectionFrame(result, loaded.frame, cameraId, parentId);
  return engineUi(<section className="camera-detection-preview" data-testid="camera-detection-preview" data-status={result.status}>
    <header><Camera size={13} /><strong>同帧检测预览</strong><span className={`sensor-status-${result.status}`}>{result.label}</span>
      <button type="button" aria-label={expanded ? '收起检测预览' : '展开检测预览'} aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>{expanded ? <ChevronDown size={13} /> : <ChevronUp size={13} />}</button></header>
    {expanded && <>
      <div ref={mountRef} className="camera-detection-image">
        {drawable ? <>
          <img src={loaded.url} alt={`相机${result.cameraId}检测帧${result.frame}`} draggable="false" />
          {result.detections.map((item, index) => {
            const box = coverBox(item.bbox, result.width, result.height, size.width, size.height);
            return box ? <div className="camera-detection-box" key={index} style={box}><span>{item.label} {formatNumber(item.confidence * 100, 1)}%</span></div> : null;
          })}
        </> : <p>{imageError || result.message || (result.drawable ? '等待对应检测图像' : result.label)}</p>}
      </div>
      <footer title={result.model}><span>帧 {formatCount(result.frame)} · {formatCount(result.count)} 目标</span><span>{formatNumber(result.inferenceMs, 0)} ms · {formatNumber(result.measuredHz, 1)} Hz</span></footer>
      <small>模型推理结果 · 独立采集帧，非实时视频同步叠框</small>
    </>}
  </section>);
}
