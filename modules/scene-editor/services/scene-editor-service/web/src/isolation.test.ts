import { readFileSync, readdirSync } from 'node:fs'
import { dirname, isAbsolute, relative, resolve } from 'node:path'
import { preProcessFile } from 'typescript'
import { describe, expect, it } from 'vitest'
import viteConfig from '../vite.config'

const root = process.cwd()
const read = (file: string) => readFileSync(resolve(root, file), 'utf8')

describe('编辑前端独立构建边界', () => {
  it('运行时代码只引用本工程文件或已声明的运行时依赖', () => {
    const deps = Object.keys(JSON.parse(read('package.json')).dependencies)
    const files = readdirSync(resolve(root, 'src'), { recursive: true, encoding: 'utf8' })
      .filter(name => /\.(ts|vue)$/.test(name) && !name.endsWith('.test.ts'))
    expect(files).toContain('main.ts')
    for (const name of files) {
      const file = resolve(root, 'src', name)
      const source = read(file)
      const script = name.endsWith('.vue')
        ? [...source.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/g)].map(match => match[1]).join('\n')
        : source
      for (const { fileName: specifier } of preProcessFile(script, true, true).importedFiles) {
        const reason = name + ' → ' + specifier
        if (specifier.startsWith('.')) {
          const target = relative(root, resolve(dirname(file), specifier))
          expect(isAbsolute(target) || target.startsWith('..'), reason).toBe(false)
        } else {
          expect(deps.some(dep => specifier === dep || specifier.startsWith(dep + '/')), reason).toBe(true)
        }
      }
    }
  })

  it('Vite 无跨目录别名，开发和预览仅代理场景契约', async () => {
    const config = typeof viteConfig === 'function'
      ? await viteConfig({ command: 'serve', mode: 'test' }) : await viteConfig
    expect(config.resolve?.alias).toBeUndefined()
    expect(config.server?.fs?.allow).toBeUndefined()
    for (const server of [config.server, config.preview]) {
      const keys = Object.keys(server?.proxy || {})
      const matches = (path: string) => keys.some(key =>
        key.startsWith('^') ? new RegExp(key).test(path) : path.startsWith(key))
      for (const path of ['/api/v1/scenarios?limit=5', '/api/v1/scenarios/id/versions',
        '/api/v1/scene-pipeline/export-xosc', '/api/v1/scene-editor/contract']) {
        expect(matches(path), path).toBe(true)
      }
      for (const path of ['/api/v1/scenarios2', '/api/v1/engine/run', '/engine-api', '/engine-ws']) {
        expect(matches(path), path).toBe(false)
      }
    }
  })
})
