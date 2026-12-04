// Convert the licensed upstream mesh with existing Three.js browser loaders.
// No geometry reconstruction, decimation, added dependency or external service.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawn } = require('node:child_process');
const runtime = 'C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1123-915-0_26.1123.915.0_x64__3k8sg7r9htsxt/dependencies/node/node_modules/playwright';
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || runtime);
const root = path.resolve(__dirname, '../..');
const sourceDir = path.join(root, 'docs/models/research-suv-source');
const output = path.join(root, 'frontend/public/models/research-suv');
const evidence = path.join(root, 'docs/verification/research-suv-2026-12-03');
const origin = 'http://127.0.0.1:5188';
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const sourceBase = 'https://raw.githubusercontent.com/autowarefoundation/sample_vehicle_launch/main/';
const expected = { 'lexus.dae': 'fccd51c2dc92a8215fbddc5006724f527484190065e6a0a43d0632ed15a458b4',
  'lexus.jpg': 'ae5addb7b0129661cea728ffd6547a0575724bc5b8e54cea3dfc7eceace22df4' };

async function main() {
  fs.mkdirSync(output, { recursive: true }); fs.mkdirSync(evidence, { recursive: true });
  const sources = {};
  for (const file of ['lexus.dae', 'lexus.jpg', 'LICENSE', 'NOTICE', 'vehicle.urdf.xacro']) {
    const bytes = fs.readFileSync(path.join(sourceDir, file));
    sources[file] = { bytes: bytes.length, sha256: hash(bytes), sourceUrl: sourceBase +
      (file === 'lexus.dae' || file === 'lexus.jpg' ? 'sample_vehicle_description/mesh/' :
        file === 'vehicle.urdf.xacro' ? 'sample_vehicle_description/urdf/' : '') +
      (file === 'vehicle.urdf.xacro' ? 'vehicle.xacro' : file) };
    if (expected[file] && expected[file] !== sources[file].sha256) throw new Error('Upstream hash mismatch: ' + file);
    if (file === 'LICENSE' || file === 'NOTICE') fs.copyFileSync(path.join(sourceDir, file), path.join(output, file));
  }
  const server = spawn(process.execPath, [path.join(root, 'frontend/node_modules/vite/bin/vite.js'),
    '--host', '127.0.0.1', '--port', '5188', '--strictPort'],
  { cwd: path.join(root, 'frontend'), stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });
  let log = '', browser;
  server.stdout.on('data', chunk => { log += chunk; }); server.stderr.on('data', chunk => { log += chunk; });
  try {
    const deadline = Date.now() + 15000;
    while (true) {
      try { if ((await fetch(origin)).ok) break; } catch {}
      if (Date.now() > deadline || server.exitCode !== null) throw new Error('Conversion Vite startup: ' + log);
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', msg => { if (msg.type() === 'error') errors.push(msg.text()); });
    await page.route('**/__source/*', route => {
      const name = new URL(route.request().url()).pathname.split('/').at(-1);
      if (!['lexus.dae', 'lexus.jpg'].includes(name)) throw new Error('Unexpected conversion source ' + name);
      return route.fulfill({ contentType: name.endsWith('.jpg') ? 'image/jpeg' : 'model/vnd.collada+xml',
        body: fs.readFileSync(path.join(sourceDir, name)) });
    });
    await page.route('**/__convert_suv__', route => route.fulfill({ contentType: 'text/html', body: `<!doctype html><meta charset="utf-8"><style>body{margin:0;background:#10191f;color:#e5eff5;font:13px sans-serif}#label{position:fixed;top:12px;left:18px;z-index:2}</style><div id="label">开放许可真实 SUV 网格 · 车顶平台/雷达为三维示意附件 · 非当前实车测量</div><script type="module">
      import * as THREE from '/node_modules/.vite/deps/three.js';
      import {ColladaLoader} from '/node_modules/three/examples/jsm/loaders/ColladaLoader.js';
      import {GLTFExporter} from '/node_modules/three/examples/jsm/exporters/GLTFExporter.js';
      import {GLTFLoader} from '/node_modules/three/examples/jsm/loaders/GLTFLoader.js';
      import {mergeVertices,mergeGeometries} from '/node_modules/three/examples/jsm/utils/BufferGeometryUtils.js';
      const image=await new Promise((resolve,reject)=>{const im=new Image;im.onload=()=>resolve(im);im.onerror=reject;im.src='/__source/lexus.jpg'});
      const canvas=document.createElement('canvas');canvas.width=1280;canvas.height=1280;
      const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0);
      // Only the two Autoware decals are removed, per the neutral presentation request.
      // All original source bytes and attribution remain beside the source model.
      ctx.fillStyle='rgb(231,231,231)';ctx.fillRect(399,831,84,76);ctx.fillRect(659,820,82,76);
      window.neutralTexture=canvas.toDataURL('image/png');
      const map=new THREE.CanvasTexture(canvas);map.colorSpace=THREE.SRGBColorSpace;map.flipY=true;
      const manager=new THREE.LoadingManager();
      const collada=await new Promise((resolve,reject)=>new ColladaLoader(manager).load('/__source/lexus.dae',resolve,undefined,reject));
      const source=collada.scene;source.name='licensed-suv-body';
      let sourceTriangles=0;
      source.traverse(object=>{if(!object.isMesh)return;
        sourceTriangles+=(object.geometry.index?.count??object.geometry.attributes.position.count)/3;
        // Weld coincident position/UV vertices before averaging normals. UV
        // islands stay separate, and no body vertices/triangles are removed.
        object.geometry.deleteAttribute('normal');
        const originalGeometry=object.geometry;object.geometry=mergeVertices(originalGeometry,1e-5);
        originalGeometry.dispose();object.geometry.computeVertexNormals();
        object.material=new THREE.MeshStandardMaterial({map,color:0xffffff,roughness:.5,metalness:.05});
        object.name='licensed-suv-body-mesh';object.userData.source='Autoware Foundation sample_vehicle_launch Lexus DAE; Apache-2.0';});
      // Independent URDF/oracle confirms source -X is the bonnet/front, +Y is up.
      // RY(-pi/2): target=(-sourceZ,sourceY,sourceX), hence front becomes -Z.
      const pose=new THREE.Group();pose.rotation.y=-Math.PI/2;pose.add(source);pose.updateMatrixWorld(true);
      const original=new THREE.Box3().setFromObject(pose),center=original.getCenter(new THREE.Vector3());
      pose.position.set(-center.x,-original.min.y,-center.z);
      const model=new THREE.Group();model.name='ego-research-suv';model.add(pose);model.updateMatrixWorld(true);
      const chassis=new THREE.Box3().setFromObject(model),size=chassis.getSize(new THREE.Vector3());
      const equipment=new THREE.Group();equipment.name='illustrative-roof-equipment';model.add(equipment);
      const dark=new THREE.MeshStandardMaterial({color:0x16222c,roughness:.5,metalness:.25});
      const silver=new THREE.MeshStandardMaterial({color:0xc3ccd0,roughness:.35,metalness:.4});
      const band=new THREE.MeshStandardMaterial({color:0x193d56,roughness:.28,metalness:.3});
      const mesh=(geometry,material,name,xyz)=>{const m=new THREE.Mesh(geometry,material);m.name=name;m.position.set(...xyz);equipment.add(m);return m};
      const roof=chassis.max.y;
      for(const x of[-.48,.48])mesh(new THREE.BoxGeometry(.06,.09,.83),dark,'roof-platform-support',[x,roof+.025,.05]);
      mesh(new THREE.BoxGeometry(1.13,.055,.94),dark,'roof-platform',[0,roof+.09,.05]);
      // maxY includes the source shark-fin antenna. Anchor four feet to the
      // actual roof skin rather than assuming that maxY is the roof surface.
      model.updateMatrixWorld(true);
      const roofFeet=[];
      for(const x of[-.48,.48])for(const z of[-.28,.38]){
        const hit=new THREE.Raycaster(new THREE.Vector3(x,roof+.5,z),new THREE.Vector3(0,-1,0)).intersectObject(pose,true)[0];
        if(!hit)throw new Error('No real roof surface below platform support');
        const top=roof+.0625,bottom=hit.point.y-.004,height=top-bottom;
        mesh(new THREE.BoxGeometry(.047,height,.055),dark,'roof-platform-foot',[x,(top+bottom)/2,z]);
        roofFeet.push({x,z,sourceRoofY:hit.point.y,bottomY:bottom,topY:top});
      }
      mesh(new THREE.CylinderGeometry(.34,.34,.027,48),silver,'lidar-base',[0,roof+.131,.02]);
      mesh(new THREE.CylinderGeometry(.155,.19,.055,40),dark,'lidar-lower-housing',[0,roof+.171,.02]);
      mesh(new THREE.CylinderGeometry(.15,.15,.095,48),band,'lidar-optical-band',[0,roof+.246,.02]);
      mesh(new THREE.CylinderGeometry(.16,.16,.025,48),silver,'lidar-top-cap',[0,roof+.306,.02]);
      const wheelMetal=new THREE.MeshStandardMaterial({color:0xbac3cc,roughness:.32,metalness:.8});
      const wheels=new THREE.Group();wheels.name='illustrative-wheel-rims';model.add(wheels);
      // Centers come from the source mesh wheel UV islands. These overlays are
      // exterior illustrations; source tire/body geometry is retained intact.
      for(const side of[-1,1])for(const z of[-1.360985,1.36986]){
        const wheel=new THREE.Group();wheel.name='wheel-rim-'+side+'-'+z;
        wheel.position.set(side>0?.924:-.932,side>0?.351309:.355169,z);wheels.add(wheel);
        const disk=new THREE.Mesh(new THREE.CylinderGeometry(.244,.244,.012,48).rotateZ(Math.PI/2),dark);disk.name='wheel-dark-recess';wheel.add(disk);
        const geometries=[];
        geometries.push(new THREE.TorusGeometry(.238,.012,8,48).rotateY(Math.PI/2));
        geometries.push(new THREE.CylinderGeometry(.054,.054,.027,24).rotateZ(Math.PI/2));
        for(let i=0;i<10;i++){const a=i*Math.PI/5,g=new THREE.BoxGeometry(.019,.172,.028);
          g.rotateX(a+.12);g.translate(0,Math.cos(a)*.143,Math.sin(a)*.143);geometries.push(g)}
        const prepared=geometries.map(g=>{const non=g.index?g.toNonIndexed():g;non.deleteAttribute('uv');if(non!==g)g.dispose();return non});
        const rim=new THREE.Mesh(mergeGeometries(prepared),wheelMetal);prepared.forEach(g=>g.dispose());
        rim.name='wheel-alloy-spokes';rim.position.x=side*.01;wheel.add(rim);
      }
      const neutralCap=new THREE.Mesh(new THREE.SphereGeometry(1,20,12),silver);
      neutralCap.name='neutral-unlettered-front-cover';neutralCap.scale.set(.105,.074,.007);
      model.updateMatrixWorld(true);
      const faceHit=new THREE.Raycaster(new THREE.Vector3(0,.72,-4),new THREE.Vector3(0,0,1)).intersectObject(pose,true)[0];
      if(!faceHit)throw new Error('Cannot attach neutral cover to actual front grille');
      const faceNormal=faceHit.face.normal.clone().transformDirection(faceHit.object.matrixWorld);
      neutralCap.position.copy(faceHit.point).addScaledVector(faceNormal,.004);
      neutralCap.quaternion.setFromUnitVectors(new THREE.Vector3(0,0,1),faceNormal);model.add(neutralCap);
      model.userData={source:'Autoware Foundation sample_vehicle_launch mesh, Apache-2.0; neutralized two decals; illustrative roof equipment',
        assetId:'autoware-lexus-research-suv',illustrative:true,preserveMaterials:true,forward:'-Z',up:'+Y',
        chassisBounds:{min:chassis.min.toArray(),max:chassis.max.toArray()}};
      const bounds=new THREE.Box3().setFromObject(model);
      window.conversion={sourceTriangles,rotationY:-Math.PI/2,translation:pose.position.toArray(),
        chassisBounds:model.userData.chassisBounds,chassisSize:size.toArray(),bounds:{min:bounds.min.toArray(),max:bounds.max.toArray()},
        roofFeet,totalTriangles:0,meshCount:0};
      model.traverse(object=>{if(object.isMesh){window.conversion.meshCount++;window.conversion.totalTriangles+=(object.geometry.index?.count??object.geometry.attributes.position.count)/3}});
      const binary=await new GLTFExporter().parseAsync(model,{binary:true,onlyVisible:true});
      const bytes=new Uint8Array(binary),parts=[];
      for(let start=0;start<bytes.length;start+=32768)parts.push(String.fromCharCode(...bytes.subarray(start,start+32768)));
      window.glb=btoa(parts.join(''));
      const reloaded=await new GLTFLoader().parseAsync(binary,'');
      window.conversion.previewedExportedGlb=true;
      const scene=new THREE.Scene();scene.background=new THREE.Color(0x18232c);scene.add(reloaded.scene);
      scene.add(new THREE.HemisphereLight(0xf4faff,0x51616d,1.5));
      for(const [xyz,intensity] of [[[ -5,8,-6],1.7],[[4,5,4],.7]]){const light=new THREE.DirectionalLight(0xffffff,intensity);light.position.set(...xyz);scene.add(light)}
      const renderer=new THREE.WebGLRenderer({antialias:true});renderer.setSize(innerWidth,innerHeight);renderer.setPixelRatio(1);
      renderer.outputColorSpace=THREE.SRGBColorSpace;document.body.append(renderer.domElement);
      const camera=new THREE.PerspectiveCamera(38,innerWidth/innerHeight,.05,50);
      window.renderView=(xyz)=>{camera.position.set(...xyz);camera.lookAt(0,.9,0);renderer.render(scene,camera)};
      window.renderView([-5.8,3.2,-6.6]);window.ready=true;
      </script>` }));
    await page.goto(origin + '/__convert_suv__', { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => window.ready, {}, { timeout: 30000 });
    const converted = await page.evaluate(() => ({ conversion: window.conversion, glb: window.glb, texture: window.neutralTexture }));
    const binary = Buffer.from(converted.glb,'base64');
    fs.writeFileSync(path.join(output, 'ego-research-suv.glb'), binary);
    fs.writeFileSync(path.join(output, 'lexus-neutral.png'), Buffer.from(converted.texture.split(',')[1], 'base64'));
    for (const [name, xyz] of [['front', [-5.8, 3.2, -6.6]], ['side', [7.8, 2.5, 0]], ['rear', [5.8, 3.1, 6.6]]]) {
      await page.evaluate(xyz => window.renderView(xyz), xyz);
      await page.screenshot({ path: path.join(evidence, 'converted-suv-' + name + '.png') });
    }
    const metadata = { assetId: 'autoware-lexus-research-suv', modelUrl: '/models/research-suv/ego-research-suv.glb',
      upstream: 'https://github.com/autowarefoundation/sample_vehicle_launch', license: 'Apache-2.0', sources,
      originalSourcesStored: 'docs/models/research-suv-source/', convertedBytes: binary.length, convertedSha256: hash(binary),
      ...converted.conversion, modifications: ['Rotate Y -pi/2, horizontal center, translate minimum Y to 0; no mesh decimation or body remodeling',
        'Remove two visible Autoware decals only: source texture rectangles [399,831,483,907] and [659,820,741,896] replaced with adjacent neutral body color RGB231',
        'Embed lossless neutral texture and preserve white body appearance; weld coincident position+UV vertices and recompute smooth normals, same source triangle count',
        'Add simple illustrative roof platform (0.055m thick), cylindrical LiDAR and four metal spoke rims over source gray wheel covers; not measured equipment',
        'Anchor four platform feet to actual source roof surfaces using downward mesh ray intersections; keep prior total platform height',
        'Cover original front emblem with a small neutral unlettered metal plate'],
      browserErrors: errors };
    fs.writeFileSync(path.join(output, 'source.json'), JSON.stringify(metadata, null, 2) + '\n');
    if (errors.length) throw new Error(JSON.stringify(errors));
    console.log(JSON.stringify(metadata));
  } finally { await browser?.close(); server.kill(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
