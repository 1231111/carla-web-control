import { describe, expect, it } from 'vitest'
import { decodeGlbBase64 } from './glbLoader'

describe('decodeGlbBase64', () => {
  it('解码带换行的 base64 并校验 GLB 魔数', () => {
    const bytes = new Uint8Array([0x67, 0x6c, 0x54, 0x46, 2, 0, 0, 0])
    const b64 = Buffer.from(bytes).toString('base64')
    const wrapped = `${b64.slice(0, 4)}\n${b64.slice(4)}`
    const buffer = decodeGlbBase64(wrapped)
    expect(Array.from(new Uint8Array(buffer))).toEqual(Array.from(bytes))
  })

  it('拒绝非 GLB 内容（如 SPA 回退的 index.html）', () => {
    const html = Buffer.from('<!DOCTYPE html><html></html>').toString('base64')
    expect(() => decodeGlbBase64(html)).toThrow('不是 GLB')
  })

  it('拒绝无效 base64', () => {
    expect(() => decodeGlbBase64('!!!not-base64!!!')).toThrow('编码无效')
  })
})
