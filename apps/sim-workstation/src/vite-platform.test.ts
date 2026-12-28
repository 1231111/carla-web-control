// @vitest-environment node
import { EventEmitter } from 'node:events'
import { readFileSync } from 'node:fs'
import type { IncomingMessage, ServerResponse } from 'node:http'
import { describe, expect, it, vi } from 'vitest'
import type { HttpProxy, ProxyOptions } from 'vite'
import { createServer as createViteServer } from 'vite'
import { createServer as createHttpServer, get } from 'node:http'
import { EXAM_LONG_READ_PATTERN, EXAM_PAGE_READ_PATTERN } from '../dev-proxy'
import platformConfig, { platformTransport } from '../vite.platform.config'

function incoming(url: string, ...extra: string[]) {
  return { url, rawHeaders: ['Host', 'localhost:5173', 'Origin', 'http://localhost:5173', 'X-AW-User', 'viewer', ...extra] } as IncomingMessage
}
function hooks(route: ProxyOptions) {
  const proxy = new EventEmitter()
  route.configure!(proxy as unknown as HttpProxy.Server, route)
  return proxy
}

describe('工作站经平台统一访问引擎', () => {
  it('only exact exam evidence routes have separate finite upstream proxy options', () => {
    const routes=platformTransport({})
    expect(Object.keys(routes).slice(0,2)).toEqual([EXAM_PAGE_READ_PATTERN,EXAM_LONG_READ_PATTERN])
    expect(routes[EXAM_LONG_READ_PATTERN].proxyTimeout).toBe(180000)
    expect(routes[EXAM_PAGE_READ_PATTERN].proxyTimeout).toBe(30000)
    expect(routes['/api'].proxyTimeout).toBe(12000)
    expect(routes['/engine-api'].proxyTimeout).toBe(32000)
    const long=new RegExp(EXAM_LONG_READ_PATTERN),pages=new RegExp(EXAM_PAGE_READ_PATTERN)
    for(const path of ['evaluation','archive','replay','comparison/run-2'])expect(long.test('/api/v1/exam/runs/run-1/'+path+'?x=1')).toBe(true)
    for(const path of ['archive-extra','archive/frames','status'])expect(long.test('/api/v1/exam/runs/run-1/'+path)).toBe(false)
    expect(pages.test('/api/v1/exam/runs/run-1/archive/frames?offset=1')).toBe(true)
    const req=incoming('/api/v1/exam/runs/run-1/evaluation','X-Forwarded-For','fake')
    expect(routes[EXAM_LONG_READ_PATTERN].bypass!(req,{}as ServerResponse,routes[EXAM_LONG_READ_PATTERN])).toBe(false)
  })

  it('real Vite proxy preserves a13second sealed-evaluation response beyond normal12second budget', async () => {
    const upstream=createHttpServer((req,res)=>{
      setTimeout(()=>{res.writeHead(200,{'content-type':'application/json'});res.end(JSON.stringify({code:0,data:{path:req.url,source:'delayed-http-fixture'}}))},13000)
    })
    await new Promise<void>(resolve=>upstream.listen(0,'127.0.0.1',resolve))
    const address=upstream.address();if(!address||typeof address==='string')throw new Error('No upstream port')
    const vite=await createViteServer({configFile:false,root:process.cwd(),logLevel:'silent',server:{host:'127.0.0.1',port:0,proxy:platformTransport({VITE_BACKEND_URL:'http://127.0.0.1:'+address.port})}})
    try{
      await vite.listen();const target=vite.httpServer?.address();if(!target||typeof target==='string')throw new Error('No Vite port')
      const started=Date.now()
      const reply=await new Promise<{status:number|undefined;body:string}>((resolve,reject)=>{
        const req=get({host:'127.0.0.1',port:target.port,path:'/api/v1/exam/runs/long-fixture/evaluation',headers:{Origin:'http://127.0.0.1:'+target.port}},res=>{
          let body='';res.on('data',chunk=>body+=chunk);res.on('end',()=>resolve({status:res.statusCode,body}))
        });req.on('error',reject);req.setTimeout(20000,()=>req.destroy(new Error('bounded fixture timeout')))
      })
      expect(reply.status).toBe(200)
      expect(JSON.parse(reply.body).data.source).toBe('delayed-http-fixture')
      expect(Date.now()-started).toBeGreaterThanOrEqual(12500)
    }finally{
      await vite.close();upstream.closeAllConnections();await new Promise<void>(resolve=>upstream.close(()=>resolve()))
    }
  },25000)

  it('默认启动和预览均保留原始路径、Host 和 Origin，不读取独立引擎变量', async () => {
    if (typeof platformConfig !== 'function') throw new Error('未配置统一入口')
    const cfg = await platformConfig({ mode: 'test', command: 'serve' })
    expect(cfg.server?.proxy).toEqual(cfg.preview?.proxy)
    expect(cfg.server?.cors).toBe(false)
    expect(cfg.preview?.cors).toBe(false)
    const routes = platformTransport({ VITE_ENGINE_BACKEND_URL: 'http://127.0.0.1:8001' })
    expect(routes['/api'].target).toBe('http://127.0.0.1:8000')
    expect(routes['/engine-api'].target).toBe(routes['/api'].target)
    expect(routes['/engine-ws'].target).toBe('ws://127.0.0.1:8000')
    expect(routes['/engine-ws'].ws).toBe(true)
    for (const route of Object.values(routes)) {
      expect(route.rewrite).toBeUndefined()
      expect(route).toMatchObject({ xfwd: false, changeOrigin: false, rewriteWsOrigin: false,
        prependPath: false, followRedirects: false })
    }
  })

  it('Docker 和 HTTPS 入口均使用唯一后端，禁止配置为网关、带凭证或带路径的 URL', () => {
    const config = platformTransport({ VITE_BACKEND_URL: 'http://platform-api:8000' })
    expect(config['/engine-api'].target).toBe('http://platform-api:8000')
    expect(config['/engine-ws'].target).toBe('ws://platform-api:8000')
    expect(platformTransport({ VITE_BACKEND_URL: 'https://management.local:8443/' })['/engine-ws'].target)
      .toBe('wss://management.local:8443')
    for (const url of ['http://127.0.0.1:8001', 'http://user@localhost', 'http://localhost/path',
      'http://localhost/?key=a', 'https://bad.example/#fragment', 'file:///test']) {
      expect(() => platformTransport({ VITE_BACKEND_URL: url })).toThrow()
    }
  })

  it.each(['/api', '/engine-api'] as const)('拒绝 %s 伪造来源、重复身份，保留账号与查询参数', path => {
    const route = platformTransport({})[path], url = path + '/status?frame=1'
    const check = (req: IncomingMessage) => route.bypass!(req, {} as ServerResponse, route)
    const req = incoming(url)
    expect(check(req)).toBeUndefined()
    expect(req.url).toBe(url)
    expect(req.rawHeaders).toEqual(incoming(url).rawHeaders)
    for (const field of ['Forwarded', 'x-forwarded-for', 'X-Forwarded-Proto', 'X-Real-IP', 'Via', 'X-AiStar-Execution-Key',
      'Origin', 'Host', 'x-aw-user']) expect(check(incoming(url, field, 'untrusted'))).toBe(false)
    expect(check(incoming(path + '-other/status'))).toBe(false)
    const response = { headers: {} as Record<string, string> }
    hooks(route).emit('proxyRes', response)
    expect(response.headers['x-aw-workstation-proxy']).toBe(path === '/engine-api' ? 'platform-api' : undefined)
  })

  it('WebSocket 升级不转发伪造地址、额外路径或重复身份', () => {
    const proxy = hooks(platformTransport({})['/engine-ws'])
    const outgoing = { destroy: vi.fn() }, socket = { destroy: vi.fn() }
    proxy.emit('proxyReqWs', outgoing, incoming('/engine-ws'), socket)
    expect(outgoing.destroy).not.toHaveBeenCalled()
    for (const request of [incoming('/engine-ws?other=1'), incoming('/engine-ws/extra'),
      incoming('/engine-ws', 'X-Forwarded-Host', 'localhost'), incoming('/engine-ws', 'X-AW-User', 'admin')]) {
      proxy.emit('proxyReqWs', outgoing, request, socket)
    }
    expect(outgoing.destroy).toHaveBeenCalledTimes(4)
    expect(socket.destroy).toHaveBeenCalledTimes(4)
  })

  it('正式 npm、Docker 及浏览器验证入口均显式选择平台配置', () => {
    const read = (name: string) => readFileSync(new URL('../' + name, import.meta.url), 'utf8')
    const scripts = JSON.parse(read('package.json')).scripts
    for (const key of ['dev', 'preview', 'build']) expect(scripts[key]).toContain('--config vite.platform.config.ts')
    expect(read('Dockerfile')).toContain('"--config", "vite.platform.config.ts"')
    for (const file of ['scripts/verify-tender-platform.cjs', 'src/modules/live-engine/renderer/verify-component.cjs',
      'src/modules/live-engine/renderer/verify-renderer.cjs']) {
      expect(read(file)).toMatch(/'--config',\s*'vite\.platform\.config\.ts'/)
    }
  })
})
