/**
 * GLB 模型加载工具（公共）。
 *
 * 轿车模型 concept-sedan.glb 是二进制文件，无法通过 GitHub 连接器快照
 * 推送到远程，远程部署只有代码没有模型本体。为此同目录另存一份
 * base64 文本编码（文本文件可正常推送，见该目录 SOURCE.md）。当前
 * Electric Fastback 整文件编码 4,914,230 字节，仍拆为
 * .glb.b64.part1 / .part2 两片（每片约 2.46MB，均低于 4MB）。加载策略：先尝试直接
 * 加载 .glb；失败时依次 fetch 两片拼接，base64 解码为 ArrayBuffer 后
 * 用 GLTFLoader.parse 加载。
 * 远程缺 .glb 本体时车辆仍可显示，不依赖用户手动放文件。
 */
import * as THREE from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js'

function createLoader(): GLTFLoader {
  const loader = new GLTFLoader()
  loader.setMeshoptDecoder(MeshoptDecoder)
  return loader
}

/** base64 文本（可含换行）解码为 ArrayBuffer，并校验 GLB 魔数。 */
export function decodeGlbBase64(text: string): ArrayBuffer {
  const compact = text.replace(/\s+/g, '')
  if (!compact || !/^[A-Za-z0-9+/]+={0,2}$/.test(compact)) {
    throw new Error('GLB base64 编码无效')
  }
  const binary = atob(compact)
  const bytes = new Uint8Array(binary.length)
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i)
  // GLB 魔数 "glTF"；SPA 回退返回的 index.html 等非模型内容在此被拒绝。
  if (bytes.length < 4 || bytes[0] !== 0x67 || bytes[1] !== 0x6c || bytes[2] !== 0x54 || bytes[3] !== 0x46) {
    throw new Error('解码内容不是 GLB 模型')
  }
  return bytes.buffer
}

async function loadViaBase64(url: string): Promise<THREE.Group> {
  const parts: string[] = []
  for (const suffix of ['.b64.part1', '.b64.part2']) {
    const resp = await fetch(`${url}${suffix}`)
    if (!resp.ok) throw new Error(`GLB base64 分片 ${suffix} 请求失败：HTTP ${resp.status}`)
    parts.push(await resp.text())
  }
  const buffer = decodeGlbBase64(parts.join(''))
  const gltf = await createLoader().parseAsync(buffer, '')
  return gltf.scene
}

/**
 * 加载 GLB 场景：先直载 .glb，失败自动回退 .glb.b64.part1/.part2 拼接解码加载。
 * onProgress 仅直载路径有字节进度；回退路径不报进度。
 */
export function loadGlbScene(
  url: string,
  onProgress?: (loaded: number, total: number) => void,
): Promise<THREE.Group> {
  return new Promise((resolve, reject) => {
    createLoader().load(
      url,
      (gltf) => resolve(gltf.scene),
      onProgress ? (evt) => onProgress(evt.loaded, evt.total) : undefined,
      () => {
        loadViaBase64(url).then(resolve, reject)
      },
    )
  })
}
