// Offline browser regression. Bundle in memory and fulfill every request locally.
// PLAYWRIGHT_MODULE may point at an existing installation outside the checkout.
const assert = require('node:assert/strict')
const path = require('node:path')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const origin = 'https://navigation.test'
const labels = ['仿真工作台', '测试任务', '场景与资产', '算法与云控', '测评报告']
// Render a recorded four-VUT Run offline. No browser operation reaches a real gateway.
const archive = require('../../../docs/verification/cloud-fleet-2026-12-15/extended/conflict.json')
const fleetRoute = '/api/v1/cloud-control/runs/' + archive.runId

function fixture(url) {
  if (url.pathname === fleetRoute) {
    const { runId, report, simulationSnapshot, total } = archive
    return { id: runId, runId, simulationSnapshot, taskId: simulationSnapshot.taskId, report,
      state: 'STOPPED', reason: '', completedSteps: total, productionAccepted: false }
  }
  if (url.pathname === fleetRoute + '/replay') {
    const start = Number(url.searchParams.get('offset')), count = Number(url.searchParams.get('limit'))
    return { ...archive, frames: archive.frames.slice(start, start + count) }
  }
  const projectId = 'fixture-project'
  const runId = 'fixture-run'
  const project = { id: projectId, name: '隔离测试项目', code: 'fixture', status: 'active' }
  const task = {
    id: 'fixture-task', projectId, name: '隔离测试任务', status: 'completed', runIds: [runId],
    executionConfig: { executionTarget: 'carla-gateway' }, scenarioVersionId: 'fixture-version',
    aggregation: { outcome: 'completed', runs: [{ runId, state: 'COMPLETED', dataStatus: 'complete' }],
      summary: { total: 1, completed: 1, failed: 0, running: 0, unknown: 0 } },
  }
  const records = {
    projects: { projects: [project] }, 'projects/fixture-project': { ...project, testTaskCount: 1, testPlanCount: 0, scenarioCount: 1 },
    'test-plans': { testPlans: [] }, 'test-tasks': { testTasks: [task] },
    scenarios: { scenarios: [] }, algorithms: { algorithms: [] }, resources: { resources: [] },
    'evaluation-rules': { evaluationRules: [] }, metrics: { metrics: [] }, evaluations: { evaluations: [] },
    'data-center/catalog': { entries: [], total: 0 }, 'data-center/overview': { counts: {}, total: 0 },
    'data-center/archive-policies': { archivePolicies: [] }, 'data-center/archives': { archives: [], total: 0 },
    'data-center/exports': { exports: [], total: 0 }, users: { users: [] }, 'audit-logs': { auditLogs: [], total: 0 },
  }
  return records[url.pathname.replace(/^\/api\/v1\//, '')]
}

async function main() {
  const { build } = await import('vite')
  const built = await build({ root: path.resolve(__dirname, '..'), logLevel: 'error',
    build: { write: false, copyPublicDir: false, minify: false } })
  const files = new Map(built.output.map(file => ['/' + file.fileName, file.code ?? file.source]))
  const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || undefined, headless: true })
  const reads = [], failures = []
  try {
    const context = await browser.newContext({ serviceWorkers: 'block' })
    await context.routeWebSocket('**/*', ws => {
      ws.onMessage(() => failures.push('Unexpected browser WebSocket message'))
    })
    await context.route('**/*', async route => {
      const req = route.request()
      const url = new URL(req.url())
      if (url.origin !== origin || req.method() !== 'GET') {
        failures.push(req.method() + ' ' + url.href)
        return route.abort()
      }
      if (req.resourceType() === 'document') return route.fulfill({ contentType: 'text/html', body: files.get('/index.html') })
      const asset = files.get(url.pathname)
      if (asset) return route.fulfill({ contentType: url.pathname.endsWith('.css') ? 'text/css' : 'text/javascript', body: asset })
      reads.push(url.pathname + url.search)
      const data = fixture(url)
      if (data) return route.fulfill({ json: { code: 0, message: 'isolated fixture', data } })
      return route.fulfill({ status: 503, json: { code: 503, message: '隔离测试，未连接服务' } })
    })
    const page = await context.newPage()
    page.setDefaultTimeout(8500)
    page.on('pageerror', error => failures.push(error.message))
    const sidebar = page.getByTestId('admin-sidebar')
    const tab = name => sidebar.getByRole('link', { name, exact: true })
    const secondary = page.getByRole('navigation', { name: '相关页面' })
    async function layout(title) {
      await tab(title).and(page.locator('[aria-current=page]')).waitFor()
      const result = await page.evaluate(() => {
        const root = document.documentElement
        return {
          x: root.scrollWidth - root.clientWidth, y: root.scrollHeight - root.clientHeight,
          hidden: [...document.querySelectorAll('.nav-item, .admin-header button, nav[aria-label="相关页面"] a')]
            .filter(element => element.getBoundingClientRect().right > root.clientWidth + 1)
            .map(element => element.textContent),
        }
      })
      assert.deepEqual(result, { x: 0, y: 0, hidden: [] }, title + ' ' + JSON.stringify(result))
    }
    for (const [width, height] of [[1920, 1080], [1366, 768]]) {
      await page.setViewportSize({ width, height })
      await page.goto(origin)
      await page.getByTestId('dashboard-view').waitFor()
      assert.deepEqual(await sidebar.locator('nav a').evaluateAll(nodes => nodes.map(a => a.ariaLabel)), labels)
      await layout(labels[0])
      await tab(labels[1]).click()
      await page.getByTestId('tasks-panel').waitFor()
      await layout(labels[1])
      await page.getByTestId('tasks-projects').click()
      await page.getByTestId('projects-panel').getByText('隔离测试项目', { exact: true }).click()
      await page.getByTestId('project-tasks').click()
      await page.waitForURL('**/tasks?projectId=fixture-project')
      await page.getByTestId('tasks-panel').getByText('隔离测试任务', { exact: true }).click()
      assert.equal(await page.getByRole('link', { name: '原始数据' }).getAttribute('href'), '/data-center?runId=fixture-run')
      assert.equal(await page.locator('a[href="/reports?runId=fixture-run"]').count(), 1)
      await page.getByRole('link', { name: '原始数据' }).click()
      await page.getByTestId('data-center-catalog').waitFor()
      assert.equal(await secondary.locator('a[href="/reports?runId=fixture-run"]').count(), 1)
      await layout(labels[4])
      await tab(labels[2]).click()
      await secondary.getByRole('link', { name: '车辆模型' }).click()
      await layout(labels[2])
      await tab(labels[3]).click()
      await secondary.getByRole('link', { name: '云控协同' }).click()
      await page.getByTestId('cloud-control-view').waitFor()
      await layout(labels[3])
      await tab(labels[4]).click()
      await secondary.getByRole('link', { name: '能力注册表' }).waitFor()
      await layout(labels[4])
      await page.getByTestId('user-area').click()
      await page.locator('#account-menu a[href="/system"]').click()
      await page.waitForURL('**/system')
      assert.equal(await sidebar.locator('nav a[aria-current]').count(), 0)
      await page.goto(origin + '/reports?mode=multi-vut&runId=' + archive.runId)
      const report = page.getByTestId('fleet-report')
      const steps = report.getByLabel('回放执行步')
      await steps.selectOption('5')
      await report.getByText(/本步告警.*V1\.V2\.conflict/).waitFor()
      assert.equal(await report.locator('tbody tr').count(), 4)
      assert.equal(await report.getByText('已确认', { exact: true }).count(), 4)
      await report.getByText('确认 960', { exact: true }).waitFor()
      await report.getByRole('button', { name: '下一页' }).click()
      await steps.locator('option').first().filter({ hasText: /^26 · 帧/ }).waitFor({ state: 'attached' })
      assert.equal(await page.getByTestId('fleet-start').count(), 0)
      await layout(labels[4])
      await page.goto(origin + '/closed-loop?runId=fixture-run')
      await page.getByTestId('live-controls-drawer').waitFor()
      assert.equal(new URL(page.url()).pathname, '/sim-workstation')
      assert.equal(await sidebar.count(), 0)
      await page.getByTestId('live-controls-close').click()
      await page.getByTestId('live-controls-drawer').waitFor({ state: 'hidden' })
      console.log('PASS desktop', width, height)
    }
    assert.ok(reads.includes('/api/v1/test-tasks?projectId=fixture-project'))
    assert.ok(reads.some(raw => raw.includes('/data-center/catalog?') && raw.includes('runId=fixture-run')))
    assert.deepEqual(failures, [])
    console.log('PASS isolated navigation fixtures, no external requests or commands')
  } finally {
    await browser.close()
  }
}
main().catch(error => { console.error(error); process.exitCode = 1 })
