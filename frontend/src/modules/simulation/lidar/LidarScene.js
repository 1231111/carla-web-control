import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MAX_POINTS } from './pointCloud.mjs';
import { WorldOverlay } from './WorldOverlay.js';
import { poseOf } from './pointCloud.mjs';
import { relativeTransform, samplePose } from './worldPose.mjs';

function disposeTree(root) {
  const geometries = new Set(), materials = new Set(), textures = new Set();
  root.traverse(obj => {
    if (obj.geometry) geometries.add(obj.geometry);
    for (const material of Array.isArray(obj.material) ? obj.material : obj.material ? [obj.material] : []) {
      materials.add(material);
      Object.values(material).forEach(value => { if (value?.isTexture) textures.add(value); });
    }
  });
  textures.forEach(t => t.dispose()); geometries.forEach(g => g.dispose()); materials.forEach(m => m.dispose());
}

export class LidarScene {
  constructor(container, onError) {
    this.container = container;
    this.disposed = false;
    this.onError = onError;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: 'high-performance' });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    this.renderer.setClearColor(0x03070b, 1);
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.frameRequest = null;
    this.lastDrawnWorld = new THREE.Matrix4();
    this.onFrame = () => this.drawFrame();
    this.onControlChange = () => this.requestRender();
    const canvas = this.renderer.domElement;
    canvas.setAttribute('aria-label', '三维激光雷达点云，拖动旋转，右键平移，滚轮缩放，双击复位');
    canvas.setAttribute('role', 'img');
    container.appendChild(canvas);
    this.scene = new THREE.Scene();
    this.scene.add(new THREE.HemisphereLight(0xc3d4df, 0x35424e, 2));
    const modelLight = new THREE.DirectionalLight(0xddebf4, 1.5);
    modelLight.position.set(-6, 12, 4); this.scene.add(modelLight);
    // Everything measured about the world lives under one group. The car stays
    // at the scene origin; this group carries the inverse of its motion, so the
    // cloud, road, markings and Actor boxes move together and never drift apart.
    this.world = new THREE.Group(); this.world.name = 'measured-world-scroll';
    this.world.matrixAutoUpdate = false;
    this.scene.add(this.world);
    this.anchorPose = null; this.poseSamples = [];
    this.scrollBasis = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
    this.overlay = new WorldOverlay(this.world);
    this.camera = new THREE.PerspectiveCamera(58, 1, 0.1, 250);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.09;
    this.controls.minDistance = 4;
    this.controls.maxDistance = 130;
    this.controls.maxPolarAngle = Math.PI / 2 - 0.015;
    this.controls.screenSpacePanning = true;
    this.controls.addEventListener('change', this.onControlChange);
    this.controls.addEventListener('start', () => {
      this.viewPreset = 'orbit';
      this.renderer.domElement.dataset.cameraAligned = 'false';
      this.renderer.domElement.dataset.viewPreset = 'orbit';
    });
    this.resetView();
    this.positions = new Float32Array(MAX_POINTS * 3);
    this.colors = new Float32Array(MAX_POINTS * 3);
    this.emphasis = new Float32Array(MAX_POINTS);
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(this.positions, 3).setUsage(THREE.DynamicDrawUsage));
    geometry.setAttribute('color', new THREE.BufferAttribute(this.colors, 3).setUsage(THREE.DynamicDrawUsage));
    geometry.setAttribute('emphasis', new THREE.BufferAttribute(this.emphasis, 1).setUsage(THREE.DynamicDrawUsage));
    geometry.setDrawRange(0, 0);
    // Bounded screen-space dots retain individual returns at every distance.
    // Depth writes avoid blending many surfaces into a saturated ground sheet.
    // The shader ceiling exceeds the panel's 1–4 slider so a contour boost is not
    // clipped: vertical structure (cars, pedestrians, poles) gets bigger, brighter
    // and harder-edged dots, while road dots stay small and dim.
    const material = new THREE.ShaderMaterial({
      uniforms: { pointSize: { value: 2.0 }, pixelRatio: { value: this.renderer.getPixelRatio() } },
      vertexColors: true, transparent: false, depthWrite: true, depthTest: true,
      alphaToCoverage: true,
      vertexShader: `attribute float emphasis; varying vec3 vColor; varying float vEmphasis;
        uniform float pointSize; uniform float pixelRatio;
        void main() { vColor = color; vEmphasis = emphasis; vec4 mv = modelViewMatrix * vec4(position, 1.0);
          float perspective = clamp(24.0 / max(4.0, -mv.z), 0.72, 1.45);
          gl_PointSize = clamp(pointSize * perspective * mix(0.9, 1.55, emphasis), 1.2, 6.2) * pixelRatio;
          gl_Position = projectionMatrix * mv; }`,
      fragmentShader: `varying vec3 vColor; varying float vEmphasis;
        void main() { float d = length(gl_PointCoord - vec2(0.5));
          float soft = clamp(fwidth(d), 0.035, 0.14) * mix(1.0, 0.6, vEmphasis);
          float coverage = 1.0 - smoothstep(0.5 - soft, 0.5, d);
          if (coverage <= 0.01) discard;
          vec3 lit = mix(vColor * mix(1.0, 1.5, vEmphasis), vec3(1.0), 0.16 * vEmphasis);
          gl_FragColor = vec4(lit, coverage);
          #include <tonemapping_fragment>
          #include <colorspace_fragment>
        }`,
    });
    this.cloud = new THREE.Points(geometry, material);
    this.cloud.frustumCulled = false;
    this.world.add(this.cloud);
    this.ego = this.createEgoReference();
    this.scene.add(this.ego);
    this.ego.visible = false;
    this.egoVisual = new THREE.Group(); this.egoVisual.name = 'ego-car-model';
    this.ego.add(this.egoVisual);
    canvas.dataset.egoModelLoaded = 'loading-model';
    new GLTFLoader().load('/models/research-suv/ego-research-suv.glb', gltf => {
      if (this.disposed) { disposeTree(gltf.scene); return; }
      try {
        const descriptor = gltf.scene.getObjectByName('ego-research-suv');
        if (descriptor) Object.assign(gltf.scene.userData, descriptor.userData);
        this.installCarModel(gltf.scene, 'research-suv');
      } catch {
        disposeTree(gltf.scene);
        canvas.dataset.egoModelLoaded = 'model-error';
        onError?.('自车三维模型加载失败，请刷新页面重试');
      }
    }, undefined, () => {
      if (this.disposed) return;
      canvas.dataset.egoModelLoaded = 'model-error';
      onError?.('自车三维模型加载失败，请刷新页面重试');
    });
    this.onDoubleClick = () => this.resetView();
    this.onContextLost = event => {
      event.preventDefault();
      this.contextLost = true;
      this.cancelFrame();
      onError?.('显卡上下文已丢失，请刷新页面恢复三维点云');
    };
    canvas.addEventListener('dblclick', this.onDoubleClick);
    canvas.addEventListener('webglcontextlost', this.onContextLost);
    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(container);
    this.resize();
  }

  scheduleFrame() {
    if (!this.disposed && !this.contextLost && this.frameRequest === null) {
      this.frameRequest = requestAnimationFrame(this.onFrame);
    }
  }

  requestRender() {
    this.needsDraw = true;
    this.scheduleFrame();
  }

  cancelFrame() {
    if (this.frameRequest !== null) cancelAnimationFrame(this.frameRequest);
    this.frameRequest = null;
  }

  drawFrame() {
    this.frameRequest = null;
    if (this.disposed || this.contextLost) return;
    const t = performance.now() / 1000 - (this.poseLag || 0);
    this.scrollWorld(t);
    // OrbitControls emits 'change' on pointer movement and during damping.
    this.controls.update();
    if (this.needsDraw || !this.lastDrawnWorld.equals(this.world.matrix)) {
      this.renderer.render(this.scene, this.camera);
      this.lastDrawnWorld.copy(this.world.matrix);
      this.needsDraw = false;
    }
    // Render between measured poses at display cadence. Once the newest sample
    // has been drawn, the next measurement or interaction will wake us again.
    if (this.anchorPose && this.poseSamples.length > 1 && t < this.poseSamples.at(-1).t) this.scheduleFrame();
  }

  createEgoReference() {
    const group = new THREE.Group();
    group.name = 'ego-reference';
    const unit = new THREE.BoxGeometry(1, 1, 1);
    this.egoOutline = new THREE.LineSegments(new THREE.EdgesGeometry(unit),
      new THREE.LineBasicMaterial({ color: 0x78949e, transparent: true, opacity: 0.18, depthWrite: false }));
    unit.dispose();
    this.egoOutline.name = 'measured-ego-bounds';
    this.egoOutline.visible = false;
    group.add(this.egoOutline);
    // This compact direction glyph has no implied vehicle dimensions.
    const heading = new THREE.BufferGeometry().setAttribute('position', new THREE.Float32BufferAttribute([
      -.45, .08, .65, 0, .08, -.85, 0, .08, -.85, .45, .08, .65,
      .45, .08, .65, 0, .08, .3, 0, .08, .3, -.45, .08, .65,
    ], 3));
    const arrow = new THREE.LineSegments(heading,
      new THREE.LineBasicMaterial({ color: 0xb3cbd1, transparent: true, opacity: .25, depthWrite: false }));
    arrow.name = 'ego-direction-symbol';
    group.add(arrow);
    return group;
  }

  installCarModel(model, kind) {
    model.updateMatrixWorld(true);
    const bounds = new THREE.Box3().setFromObject(model), size = bounds.getSize(new THREE.Vector3());
    const chassis = model.userData.chassisBounds;
    if (![size.x, size.y, size.z].every(value => Number.isFinite(value) && value > .0001)
      || !Array.isArray(chassis?.min) || !Array.isArray(chassis?.max)
      || chassis.min.length !== 3 || chassis.max.length !== 3
      || ![...chassis.min, ...chassis.max].every(Number.isFinite)) {
      throw new Error('Invalid illustrative vehicle model bounds');
    }
    const chassisBounds = new THREE.Box3(new THREE.Vector3(...chassis.min), new THREE.Vector3(...chassis.max));
    const chassisSize = chassisBounds.getSize(new THREE.Vector3());
    if (![chassisSize.x, chassisSize.y, chassisSize.z].every(value => value > .0001)) {
      throw new Error('Invalid illustrative vehicle chassis dimensions');
    }
    // Preserve the source's curved body and original material distinctions.
    // Roof equipment is excluded from chassis fit so the SUV stays proportional.
    model.position.sub(chassisBounds.getCenter(new THREE.Vector3()));
    const previous = [...this.egoVisual.children];
    this.egoVisual.add(model);
    for (const child of previous) { this.egoVisual.remove(child); disposeTree(child); }
    this.egoModelDimensions = size;
    this.egoModelChassisDimensions = chassisSize;
    this.egoVisual.userData.model = kind;
    this.fitCarModel();
    this.renderer.domElement.dataset.egoModelLoaded = kind;
    this.requestRender();
  }

  fitCarModel() {
    if (!this.egoModelChassisDimensions) return;
    const chassis = this.egoModelChassisDimensions;
    const measured = this.egoOutline.visible && this.ego.userData.measuredSize;
    let scale;
    if (measured) {
      scale = Math.min(this.egoOutline.scale.x / chassis.x, this.egoOutline.scale.z / chassis.z);
      const bottomOffset = new THREE.Vector3(0, (chassis.y * scale - this.egoOutline.scale.y) / 2, 0)
        .applyQuaternion(this.egoOutline.quaternion);
      this.egoVisual.position.copy(this.egoOutline.position).add(bottomOffset);
      this.egoVisual.quaternion.copy(this.egoOutline.quaternion);
    } else {
      scale = 4.7 / chassis.z;
      this.egoVisual.position.set(0, chassis.y * scale / 2 + .04, 0);
      this.egoVisual.quaternion.identity();
    }
    this.egoVisual.scale.setScalar(scale);
    this.ego.userData.source = measured
      ? 'Illustrative 3D SUV from an openly licensed model, uniformly fitted to measured ego footprint and bottom; not the measured exterior or a LiDAR return'
      : 'Illustrative 3D SUV from an openly licensed model, default 4.7 m chassis length; not measured dimensions or a LiDAR return';
    this.egoVisual.userData.source = this.ego.userData.source;
    this.egoVisual.userData.displayFit = {
      kind: measured ? 'measured-footprint' : 'illustrative', proportionsPreserved: true,
      chassisDimensions: chassis.toArray(), measuredDimensions: measured ? this.egoOutline.scale.toArray() : null, scale,
    };
    this.renderer.domElement.dataset.egoReferenceMode = measured ? 'measured-model' : 'model';
  }

  updateEgoReference(ego) {
    const box = ego?.bounding_box, center = box?.location, extent = box?.extent;
    const signature = JSON.stringify([ego?.id, box]);
    if (signature === this.egoReferenceSignature) return;
    this.egoReferenceSignature = signature;
    this.requestRender();
    const measured = center && extent && [center.x, center.y, center.z, extent.x, extent.y, extent.z].every(Number.isFinite)
      && [extent.x, extent.y, extent.z].every(value => value > 0 && value < 50);
    this.egoOutline.visible = !!measured;
    this.ego.userData.measuredSize = !!measured;
    if (!measured) { this.fitCarModel(); return; }
    this.egoOutline.position.set(center.y, center.z, -center.x);
    this.egoOutline.scale.set(extent.y * 2, extent.z * 2, extent.x * 2);
    const rotation = box.rotation || {}, pose = poseOf({ location: { x: 0, y: 0, z: 0 },
      rotation: { yaw: rotation.yaw ?? 0, pitch: rotation.pitch ?? 0, roll: rotation.roll ?? 0 } });
    if (!pose) {
      this.egoOutline.visible = false; this.ego.userData.measuredSize = false;
      this.fitCarModel();
      return;
    }
    const m = pose.m;
    this.egoOutline.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(
      new THREE.Vector3(m[4], m[7], -m[1]), new THREE.Vector3(m[5], m[8], -m[2]),
      new THREE.Vector3(-m[3], -m[6], m[0])));
    this.fitCarModel();
  }

  resetView(preset = 'pointcloud') {
    // Flush orbit inertia before applying a preset, including after a drag.
    const damping = this.controls.enableDamping;
    this.controls.enableDamping = false;
    this.controls.update();
    this.viewPreset = preset;
    this.camera.up.set(0, 1, 0);
    this.controls.target.set(0, 1, -12);
    const calibrated = (preset === 'camera' || preset === 'follow') && this.cameraGeometry;
    this.camera.fov = calibrated ? this.cameraGeometry.verticalFov : 58;
    if (preset === 'top') { this.controls.target.set(0, 0, -12); this.camera.position.set(0, 64, -11.9); }
    else if (calibrated) {
      const { mount } = this.cameraGeometry, pose = poseOf(mount), m = pose.m;
      this.camera.position.set(pose.p.y, pose.p.z, -pose.p.x);
      const forward = new THREE.Vector3(m[3], m[6], -m[0]);
      this.camera.up.set(m[5], m[8], -m[2]);
      this.controls.target.copy(this.camera.position).addScaledVector(forward, 20);
    } else { this.controls.target.set(0, .5, -13); this.camera.position.set(9, 20, 23); }
    this.renderer.domElement.dataset.cameraAligned = String(!!calibrated);
    this.renderer.domElement.dataset.viewPreset = calibrated ? 'camera' : preset === 'top' ? 'top' : 'pointcloud';
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.controls.enableDamping = damping;
    this.requestRender();
  }

  setCameraGeometry(profile) {
    if (!profile || !poseOf(profile.mount) || ![profile.width, profile.height, profile.fov].every(Number.isFinite)
      || profile.width <= 0 || profile.height <= 0 || profile.fov <= 1 || profile.fov >= 179) {
      if (this.cameraGeometry) {
        this.cameraGeometry = null; this.cameraSignature = null;
        this.renderer.domElement.dataset.cameraAligned = 'false';
        if (this.viewPreset === 'follow' || this.viewPreset === 'camera') this.resetView(this.viewPreset);
      }
      return;
    }
    const signature = JSON.stringify([profile.mount, profile.width, profile.height, profile.fov]);
    if (this.cameraSignature === signature) return;
    this.cameraSignature = signature;
    this.cameraGeometry = { ...profile, verticalFov: 2 * Math.atan(Math.tan(profile.fov * Math.PI / 360)
      / (profile.width / profile.height)) * 180 / Math.PI };
    if (this.viewPreset === 'follow' || this.viewPreset === 'camera') this.resetView(this.viewPreset);
  }

  resize() {
    const w = this.container.clientWidth, h = this.container.clientHeight;
    if (w < 1 || h < 1) return;
    this.camera.aspect = w / h; this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h, false);
    this.requestRender();
  }

  /** The pose the current cloud and overlay are anchored to. A scan is only
   * exact in the frame it was captured in; this is that frame's ego pose. */
  setAnchorPose(ego, t = 0) {
    this.anchorPose = poseOf(ego) ? ego : null;
    this.anchorTime = Number.isFinite(t) ? t : 0;
    if (!this.anchorPose) this.resetWorldTransform();
    this.scheduleFrame();
  }
  /** Ascending `{t: seconds, ego}` samples plus the render delay that keeps the
   * render instant inside the newest interpolation window. */
  setPoseSamples(samples, lag = 0) {
    this.poseSamples = Array.isArray(samples) ? samples : [];
    this.poseLag = Number.isFinite(lag) && lag > 0 ? lag : 0;
    this.scheduleFrame();
  }
  resetWorldTransform() {
    this.world.matrix.identity();
    this.world.matrixWorldNeedsUpdate = true;
    if (this.worldOffset !== '0,0') {
      this.worldOffset = '0,0';
      this.renderer.domElement.dataset.worldOffset = '0,0';
    }
  }
  /** Re-place the measured world in the car's interpolated frame. */
  scrollWorld(t) {
    // Both ends come from the same interpolated timeline, so the transform is
    // exactly identity at the instant a scan is anchored and then grows by one
    // frame of travel per frame: no start offset, no per-sample correction.
    const anchor = this.anchorPose ? (samplePose(this.poseSamples, this.anchorTime) || this.anchorPose) : null;
    const now = samplePose(this.poseSamples, t) || anchor;
    const relative = relativeTransform(anchor, now);
    if (!relative) { this.resetWorldTransform(); return; }
    for (let i = 0; i < 3; i += 1) this.scrollBasis[i].fromArray(relative.basis[i]);
    this.world.matrix.makeBasis(this.scrollBasis[0], this.scrollBasis[1], this.scrollBasis[2]);
    this.world.matrix.setPosition(relative.position[0], relative.position[1], relative.position[2]);
    this.world.matrixWorldNeedsUpdate = true;
    // Observability hook: metres the held world has slid behind the car.
    const offset = `${relative.position[0].toFixed(3)},${relative.position[2].toFixed(3)}`;
    if (offset !== this.worldOffset) {
      this.worldOffset = offset;
      this.renderer.domElement.dataset.worldOffset = offset;
    }
  }
  setCloud(data) {
    this.positions.set(data.positions); this.colors.set(data.colors);
    if (data.emphasis?.length) this.emphasis.set(data.emphasis);
    else this.emphasis.fill(0, 0, data.count);
    if (data.count > 0) {
      for (const attribute of Object.values(this.cloud.geometry.attributes)) {
        attribute.clearUpdateRanges();
        attribute.addUpdateRange(0, data.count * attribute.itemSize);
        attribute.needsUpdate = true;
      }
    }
    this.cloud.geometry.setDrawRange(0, data.count);
    this.renderer.domElement.dataset.pointCount = String(data.count);
    this.requestRender();
  }
  setPointSize(value) {
    if (Number.isFinite(value)) {
      this.cloud.material.uniforms.pointSize.value = Math.min(4, Math.max(1, value));
      this.requestRender();
    }
  }
  setEgoVisible(visible) {
    if (this.ego.visible === visible) return;
    this.ego.visible = visible;
    this.requestRender();
  }
  setRoad(data) { this.overlay.setRoad(data); this.updateOverlayStats(); }
  setActors(actors, ego) { this.updateEgoReference(ego); this.overlay.setActors(actors, ego); this.updateOverlayStats(); }
  setOverlayVisible(on) { this.overlay.setVisible(on); this.updateOverlayStats(); }
  updateOverlayStats() {
    const data = this.renderer.domElement.dataset;
    data.overlayCounts = JSON.stringify(this.overlay.counts);
    data.overlayVisible = String(this.overlay.root.visible);
    data.roadVisible = String(this.overlay.road.visible);
    data.roadPosition = JSON.stringify(this.overlay.road.position.toArray());
    data.roadRotation = String(this.overlay.road.rotation.y);
    this.requestRender();
  }
  dispose() {
    if (this.disposed) return;
    this.disposed = true;
    this.cancelFrame();
    this.observer.disconnect();
    this.controls.removeEventListener('change', this.onControlChange);
    this.controls.dispose();
    const canvas = this.renderer.domElement;
    canvas.removeEventListener('dblclick', this.onDoubleClick); canvas.removeEventListener('webglcontextlost', this.onContextLost);
    this.overlay.dispose(); disposeTree(this.scene); this.renderer.dispose(); canvas.remove();
  }
}
