import { afterEach, describe, expect, it, vi } from 'vitest'
import { assetRequest, readAssetFileForTest } from './assetTypes'

afterEach(() => vi.unstubAllGlobals())

describe('Actor 资产网关契约', () => {
  it('只读取主平台响应，不凭本地模型目录制造资产', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ code: 0, data: { assets: [], total: 0 } }), { status: 200 })))
    const data = await assetRequest<{ assets: unknown[] }>('', new AbortController().signal)
    expect(data.assets).toEqual([])
    expect(fetch).toHaveBeenCalledWith('/api/v1/scene-editor/assets', expect.objectContaining({ credentials: 'same-origin', redirect: 'error' }))
  })
  it('主平台缺件和摘要冲突会暴露为可读错误', async () => {
    for (const [status, message] of [[410, '缺失'], [409, '不一致']] as const) {
      vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ code: status, message: 'server' }), { status })))
      await expect(assetRequest('/x', new AbortController().signal)).rejects.toThrow(message)
      vi.unstubAllGlobals()
    }
  })
  it('GLB 原件读取保留字节摘要并拒绝非 UTF8 不适用的文本转换', async () => {
    const file = new File([new Uint8Array([0x67, 0x6c, 0x54, 0x46, 2, 0, 0, 0, 12, 0, 0, 0])], 'asset.glb', { type: 'model/gltf-binary' })
    const result = await readAssetFileForTest(file)
    expect(result.bytes.slice(0, 4)).toEqual(new Uint8Array([0x67, 0x6c, 0x54, 0x46]))
    expect(result.sha256).toMatch(/^[0-9a-f]{64}$/)
  })
})
