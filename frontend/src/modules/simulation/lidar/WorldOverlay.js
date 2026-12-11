import * as THREE from 'three';
import { ACTOR_STYLES, actorPlacement, crosswalkTriangles, directionArrowTriangles, markingTriangles, planarPose, roadTransform, surfaceTriangles } from './worldOverlay.mjs';

function releaseGeometry(root) {
  const geometries = new Set();
  root.traverse(object => { if (object.geometry && !object.isSprite) geometries.add(object.geometry); });
  geometries.forEach(geometry => geometry.dispose());
  root.clear();
}

// Road features share a transform but overlap with different translucent colors.
// Keep their previous back-to-front mesh order inside a single indexed draw.
function roadMesh(features, material) {
  let vertexCount = 0;
  for (const feature of features) vertexCount += feature.vertices.length / 3;
  const positions = new Float32Array(vertexCount * 3);
  const colors = new Float32Array(vertexCount * 4);
  const IndexArray = vertexCount > 65535 ? Uint32Array : Uint16Array;
  const indices = new THREE.BufferAttribute(new IndexArray(vertexCount), 1).setUsage(THREE.DynamicDrawUsage);
  const bounds = new THREE.Box3();
  const rgb = new THREE.Color();
  let start = 0;
  const ranges = features.map(({ vertices, color, opacity }) => {
    const count = vertices.length / 3;
    positions.set(vertices, start * 3);
    const center = bounds.setFromArray(positions.subarray(start * 3, (start + count) * 3)).getCenter(new THREE.Vector3());
    rgb.setHex(color);
    for (let i = start; i < start + count; i += 1) {
      rgb.toArray(colors, i * 4);
      colors[i * 4 + 3] = opacity;
      indices.array[i] = i;
    }
    const range = { start, count, center, depth: 0 };
    start += count;
    return range;
  });
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute('color', new THREE.BufferAttribute(colors, 4));
  geometry.setIndex(indices);
  const mesh = new THREE.Mesh(geometry, material);
  mesh.renderOrder = -2;
  mesh.name = 'OpenDRIVE-road-features';
  const clip = new THREE.Matrix4();
  const direction = new THREE.Vector3(NaN, NaN, NaN);
  mesh.onBeforeRender = (_renderer, _scene, camera) => {
    // Three sorts transparent meshes by clip-space Z of each bounding sphere
    // center. Translation adds the same depth to every feature.
    clip.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse).multiply(mesh.matrixWorld);
    const m = clip.elements;
    if (direction.x === m[2] && direction.y === m[6] && direction.z === m[10]) return;
    direction.set(m[2], m[6], m[10]);
    for (const range of ranges) range.depth = range.center.dot(direction);
    ranges.sort((a, b) => b.depth - a.depth || a.start - b.start);
    let offset = 0;
    let changed = false;
    for (const range of ranges) {
      if (indices.array[offset] !== range.start) {
        for (let i = 0; i < range.count; i += 1) indices.array[offset + i] = range.start + i;
        changed = true;
      }
      offset += range.count;
    }
    if (changed) indices.needsUpdate = true;
  };
  return mesh;
}

// The engine's LiDAR returns in this build carry static world geometry only: a
// car parked 14 m away on a legal lane left a 6 m hole with no returns at all.
// Actor outlines therefore cannot come from the scan, so they are drawn as dots
// on the measured bounding box. Every dot is labelled as Actor truth, never as a
// LiDAR detection. Sampling the unit cube keeps them in step with the wireframe.
const OUTLINE_STEPS = 12;
const OUTLINE_DOT_COLOR = { vehicle: 0xa9f6ff, pedestrian: 0xffb2f6 };
const CUBE_CORNERS = [-0.5, 0.5];
function outlineDotPositions(steps) {
  const values = [];
  for (let axis = 0; axis < 3; axis += 1) {
    for (const a of CUBE_CORNERS) {
      for (const b of CUBE_CORNERS) {
        for (let s = 0; s <= steps; s += 1) {
          const v = [0, 0, 0];
          v[axis] = -0.5 + s / steps;
          v[(axis + 1) % 3] = a;
          v[(axis + 2) % 3] = b;
          values.push(v[0], v[1], v[2]);
        }
      }
    }
  }
  return new Float32Array(values);
}
function outlineCornerPositions() {
  const values = [];
  for (const x of CUBE_CORNERS) for (const y of CUBE_CORNERS) for (const z of CUBE_CORNERS) values.push(x, y, z);
  return new Float32Array(values);
}

// Every object in this group is map/Actor truth, never an inferred LiDAR detection.
export class WorldOverlay {
  constructor(scene) {
    this.root = new THREE.Group(); this.root.name = 'CARLA-map-actor-ground-truth';
    this.road = new THREE.Group(); this.road.name = 'OpenDRIVE-ground-truth';
    this.actors = new THREE.Group(); this.actors.name = 'CARLA-Actor-ground-truth';
    this.root.add(this.road, this.actors);
    this.materials = new Map(); this.actorObjects = new Map();
    this.signalActorIds = new Set();
    this.signalObjects = [];
    this.ego = null; this.anchor = null; this.disposed = false;
    this.counts = { surfaces: 0, markings: 0, crosswalks: 0, directionArrows: 0, trafficLights: 0, actors: 0 };
    if (scene) this.attach(scene);
  }
  attach(scene) { scene.add(this.root); return this; }
  material(color, opacity = 1, wireframe = false) {
    const key = `mesh:${color}:${opacity}:${wireframe}`;
    if (!this.materials.has(key)) this.materials.set(key, new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide,
      transparent: opacity < 1, opacity, wireframe, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1 }));
    return this.materials.get(key);
  }
  lineMaterial(color, opacity) {
    const key = `line:${color}:${opacity}`;
    if (!this.materials.has(key)) this.materials.set(key, new THREE.LineBasicMaterial({ color,
      transparent: true, opacity, depthWrite: false }));
    return this.materials.get(key);
  }
  setRoad(data) {
    releaseGeometry(this.road);
    this.signalActorIds.clear();
    this.signalObjects = [];
    this.anchor = data?.ok && planarPose(data.ego) ? data.ego : null;
    Object.assign(this.counts, { surfaces: 0, markings: 0, crosswalks: 0, directionArrows: 0, trafficLights: 0 });
    if (!this.anchor) { this.road.visible = false; return; }
    const features = [];
    const addFeature = (kind, vertices, color, opacity) => {
      if (!vertices.length) return;
      features.push({ vertices, color, opacity });
      this.counts[kind] += 1;
    };
    for (const surface of (Array.isArray(data.surfaces) ? data.surfaces : []).slice(0, 800)) {
      addFeature('surfaces', surfaceTriangles(surface), surface.kind === 'walk' ? 0x43536a : surface.junction ? 0x24354b : 0x17283f, 0.1);
    }
    for (const mark of (Array.isArray(data.markings) ? data.markings : []).slice(0, 1600)) {
      addFeature('markings', markingTriangles(mark), String(mark.color || '').toLowerCase().includes('yellow') ? 0xffd74f : 0xc8e4ff, 0.28);
    }
    for (const crossing of (Array.isArray(data.crosswalks) ? data.crosswalks : []).slice(0, 200)) {
      addFeature('crosswalks', crosswalkTriangles(crossing), 0xd9ecff, 0.36);
    }
    for (const arrow of (Array.isArray(data.direction_arrows) ? data.direction_arrows : []).slice(0, 200)) {
      addFeature('directionArrows', directionArrowTriangles(arrow), 0xf2f7ff, 0.86);
    }
    if (features.length) {
      if (!this.materials.has('road-features')) {
        this.materials.set('road-features', new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true,
          // Each flat triangle needs exactly one pass even when neighboring features have opposite winding.
          side: THREE.DoubleSide, forceSinglePass: true, depthWrite: false,
          polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1 }));
      }
      this.road.add(roadMesh(features, this.materials.get('road-features')));
    }
    for (const light of (Array.isArray(data.traffic_lights) ? data.traffic_lights : []).slice(0, 300)) {
      if (![light.fwd, light.right].every(Number.isFinite)) continue;
      const color = { red: 0xff514c, yellow: 0xffd54f, green: 0x47ef9c }[light.color] || 0x8491a4;
      const measured = light.position_source === 'carla_light_box' &&
        [light.up, light.size?.width, light.size?.height, light.size?.length].every(Number.isFinite);
      // The real head box is already in CARLA world coordinates, converted by
      // the backend. Origins from older APIs remain explicit schematic glyphs.
      const glyph = new THREE.Mesh(measured ? new THREE.BoxGeometry(light.size.width, light.size.height, light.size.length)
        : new THREE.OctahedronGeometry(0.22), this.material(color, measured ? 0.07 : 0.36, !measured));
      if (measured) {
        const outline = new THREE.LineSegments(new THREE.EdgesGeometry(glyph.geometry), this.lineMaterial(color, 0.58));
        outline.name = 'traffic-light-truth-outline'; glyph.add(outline);
      }
      glyph.position.set(light.right, Number.isFinite(light.up) ? light.up : 0, -light.fwd);
      glyph.rotation.y = Number.isFinite(light.yaw) ? -light.yaw * Math.PI / 180 : 0;
      glyph.name = measured ? 'traffic-light-measured-head' : 'traffic-light-actor-origin-schematic';
      glyph.userData.source = light.position_source || 'legacy_actor_origin';
      glyph.userData.actorId = light.actor_id; glyph.userData.boxId = light.id;
      glyph.userData.measured = measured;
      glyph.userData.tooltip = `信号灯 #${light.actor_id ?? light.id ?? '—'} · 地图 / Actor 真值，非点云感知结果`;
      this.road.add(glyph);
      this.signalObjects.push(glyph);
      if (light.actor_id !== undefined) this.signalActorIds.add(String(light.actor_id));
      this.counts.trafficLights += 1;
    }
    this.setEgo(this.ego || this.anchor);
  }
  setEgo(ego) {
    this.ego = ego;
    this.updateRoadTransform();
    this.syncActors();
    this.updateSignalStates();
  }
  updateRoadTransform() {
    const transform = roadTransform(this.anchor, this.ego);
    this.road.visible = !!transform;
    if (transform) {
      this.road.position.fromArray(transform.position);
      const [x, y, z] = transform.basis;
      this.road.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(new THREE.Vector3(...x), new THREE.Vector3(...y), new THREE.Vector3(...z)));
    }
  }
  setActors(actors, ego) {
    this.actorData = Array.isArray(actors) ? actors.slice(0, 512) : [];
    if (ego !== undefined) this.ego = ego;
    this.syncActors();
    this.updateSignalStates();
    if (ego !== undefined) this.updateRoadTransform();
  }
  createActor(actor, placement) {
    const group = new THREE.Group(); group.name = `${placement.style.label} ${actor.id} · 真值位置`;
    const box = new THREE.BoxGeometry(1, 1, 1);
    const geometry = new THREE.EdgesGeometry(box); box.dispose();
    const edges = new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({ color: placement.style.color,
      transparent: true, opacity: placement.kind === 'pedestrian' ? 0.62 : 0.58, depthWrite: false }));
    edges.name = 'truth-extent'; group.add(edges);
    this.addOutlineDots(edges, placement);
    // Pedestrian glyph remains visible even when a sparse scan misses the silhouette.
    if (placement.kind === 'pedestrian') {
      const person = new THREE.Group(); person.name = 'pedestrian-truth-glyph';
      const body = new THREE.Mesh(new THREE.CapsuleGeometry(0.14, 0.55, 4, 8), this.material(ACTOR_STYLES.pedestrian.color, 0.48, true));
      body.position.y = 1; person.add(body);
      const head = new THREE.Mesh(new THREE.SphereGeometry(0.16, 8, 6), this.material(ACTOR_STYLES.pedestrian.color, 0.58, true));
      head.position.y = 1.55; person.add(head); group.add(person);
    }
    if (placement.kind === 'pedestrian' && typeof document !== 'undefined') {
      const canvas = document.createElement('canvas'); canvas.width = 256; canvas.height = 48;
      const ctx = canvas.getContext('2d');
      if (ctx) {
        ctx.fillStyle = 'rgba(5, 15, 32, 0.24)'; ctx.fillRect(0, 0, 256, 48);
        ctx.font = '24px "Microsoft YaHei", sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillStyle = `#${new THREE.Color(placement.style.color).getHexString()}`;
        ctx.fillText(`${placement.style.label} #${actor.id}`, 128, 24);
        const texture = new THREE.CanvasTexture(canvas);
        const material = new THREE.SpriteMaterial({ map: texture, transparent: true, opacity: 0.72,
          depthTest: true, depthWrite: false, sizeAttenuation: false });
        const label = new THREE.Sprite(material); label.name = 'truth-label'; label.scale.set(0.075, 0.014, 1);
        group.add(label);
      }
    }
    this.actors.add(group); return group;
  }
  addOutlineDots(edges, placement) {
    const color = OUTLINE_DOT_COLOR[placement.kind] || placement.style.color;
    // Screen-space size, not metres. A 0.2 m world dot is barely one pixel past
    // ~40 m, which is exactly the distance where the user reported the vehicle
    // outline as unreadable; annotations must stay legible at every range.
    // Size is in device pixels (renderer pixel ratio is capped at 1.75).
    const size = placement.kind === 'pedestrian' ? 3.6 : 5.0;
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(outlineDotPositions(OUTLINE_STEPS), 3));
    const dots = new THREE.Points(geometry, new THREE.PointsMaterial({ color, size, sizeAttenuation: false,
      transparent: true, opacity: 0.95, depthWrite: false }));
    dots.name = 'truth-outline-dots';
    dots.userData.source = 'Actor bounding box sampled dots; not LiDAR returns';
    edges.add(dots);
    const cornerGeometry = new THREE.BufferGeometry();
    cornerGeometry.setAttribute('position', new THREE.BufferAttribute(outlineCornerPositions(), 3));
    const corners = new THREE.Points(cornerGeometry, new THREE.PointsMaterial({ color, size: size * 1.7,
      sizeAttenuation: false, transparent: true, opacity: 0.98, depthWrite: false }));
    corners.name = 'truth-outline-corners';
    corners.userData.source = 'Actor bounding box corners; not LiDAR returns';
    edges.add(corners);
  }
  updateSignalStates() {
    const states = new Map((this.actorData || []).filter(actor => typeof actor.traffic_light_state === 'string')
      .map(actor => [String(actor.id), actor.traffic_light_state.toLowerCase()]));
    for (const head of this.signalObjects) {
      const state = states.get(String(head.userData.actorId));
      if (state !== undefined) {
        const color = { red: 0xff514c, yellow: 0xffd54f, green: 0x47ef9c }[state] || 0x8491a4;
        head.material = this.material(color, head.userData.measured ? 0.07 : 0.36, !head.userData.measured);
        const outline = head.getObjectByName('traffic-light-truth-outline');
        if (outline) outline.material = this.lineMaterial(color, 0.58);
      }
    }
  }
  syncActors() {
    const active = new Set();
    for (const actor of this.actorData || []) {
      const placement = actorPlacement(actor, this.ego);
      if (!placement || actor.id === undefined) continue;
      // Real lamp heads already represent this traffic-light Actor. Do not add
      // a second oversized box at its pole origin.
      if (placement.kind === 'trafficLight' && this.road.visible && this.signalActorIds.has(String(actor.id))) continue;
      const id = String(actor.id); active.add(id);
      let group = this.actorObjects.get(id);
      if (group && group.userData.kind !== placement.kind) { this.removeActor(id); group = null; }
      if (!group) { group = this.createActor(actor, placement); group.userData.kind = placement.kind; this.actorObjects.set(id, group); }
      group.position.fromArray(placement.position);
      if (placement.basis) {
        const [x, y, z] = placement.basis;
        const matrix = new THREE.Matrix4().makeBasis(new THREE.Vector3(...x), new THREE.Vector3(...y), new THREE.Vector3(...z));
        group.quaternion.setFromRotationMatrix(matrix);
      } else group.rotation.set(0, placement.rotationY, 0);
      const edges = group.children[0]; edges.scale.fromArray(placement.size);
      const centerY = placement.measuredCenter ? 0 : placement.size[1] / 2;
      edges.position.y = centerY;
      const person = group.getObjectByName('pedestrian-truth-glyph');
      if (person) person.position.y = centerY - placement.size[1] / 2;
      const label = group.getObjectByName('truth-label'); if (label) label.position.y = centerY + placement.size[1] / 2 + 0.7;
      group.userData.measuredSize = placement.measuredSize;
      group.userData.measuredCenter = placement.measuredCenter;
      group.userData.source = 'CARLA Actor truth; not a perception result';
      group.userData.actorId = actor.id;
      group.userData.tooltip = `${placement.style.label} #${actor.id} · Actor 真值位置，非点云感知结果`;
    }
    for (const id of this.actorObjects.keys()) if (!active.has(id)) this.removeActor(id);
    this.counts.actors = this.actorObjects.size;
  }
  removeActor(id) {
    const group = this.actorObjects.get(id); if (!group) return;
    group.traverse(object => {
      if (object.isLineSegments || object.isPoints) object.material.dispose();
      if (object.isSprite) { object.material.map?.dispose(); object.material.dispose(); }
    });
    releaseGeometry(group); group.removeFromParent(); this.actorObjects.delete(id);
  }
  setVisible(on) { this.root.visible = !!on; }
  dispose() {
    if (this.disposed) return; this.disposed = true;
    for (const id of this.actorObjects.keys()) this.removeActor(id);
    releaseGeometry(this.road); this.materials.forEach(material => material.dispose()); this.materials.clear();
    this.root.removeFromParent(); this.root.clear();
  }
}
