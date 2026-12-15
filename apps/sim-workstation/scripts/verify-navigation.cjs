// Offline browser regression. Bundle in memory and fulfill every request locally.
// PLAYWRIGHT_MODULE may point at an existing installation outside the checkout.
const assert = require('node:assert/strict')
const { createHash } = require('node:crypto')
const path = require('node:path')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const origin = 'https://navigation.test'
const labels = ['仿真工作台', '测试任务', '场景与资产', '算法与云控', '测评报告']
// Render a recorded four-VUT Run offline. No browser operation reaches a real gateway.
const archive = require('../../../docs/verification/cloud-fleet-2026-12-15/extended/conflict.json')
const fleetRoute = '/api/v1/cloud-control/runs/' + archive.runId
// Test-only API responses. No timeline record is saved to the platform.
const singleRunId = 'fixture-run'
function timelineFixture(url, fleet) {
  const frames = fleet ? archive.frames : [{ step: 1, frame: 101, simulationTime: 0.05,
    events: ['离线测试事件'], alerts: ['离线测试告警'] }]
  const offset = Number(url.searchParams.get('offset')), limit = Number(url.searchParams.get('limit'))
  return { runId: fleet ? archive.runId : singleRunId, mode: fleet ? 'multi-vut' : 'single-ai',
    total: frames.length, offset, frames: frames.slice(offset, offset + limit).map(item => ({
      step: item.step, frame: item.frame, simulationTime: item.simulationTime,
      events: item.injection ? [item.injection.vutId + '.injection.' + item.injection.kind] : item.events ?? [],
      alerts: item.alerts, objectSha256: createHash('sha256').update(JSON.stringify(item)).digest('hex'),
    })) }
}

function fixture(url) {
  if (url.pathname === '/api/v1/runs/' + archive.runId + '/timeline') return timelineFixture(url, true)
  if (url.pathname === '/api/v1/runs/' + singleRunId + '/timeline') return timelineFixture(url, false)
  if (url.pathname === '/api/v1/runs/' + singleRunId + '/frames/101') {
    return { frame: 101, simulationTime: .05, commandId: '12345678-0000-4000-b000-000000000001',
      recordedFrame: { schemaVersion: 'aw-hil.carla-run-frame/1', frame: 101, simulationTime: .05, wallStepMs: 12, ego: null,
        control: { source: 'external', throttle: .25, brake: 0, steer: -.4 } } }
  }
  if (url.pathname === '/api/v1/runs/' + archive.runId + '/frames/' + archive.frames[5].frame) {
    const { frame, step, inputFrame, simulationTime, status, alerts, vehicles } = archive.frames[5]
    return { frame, step, inputFrame, simulationTime, status, alerts, vehicles }
  }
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
  const runId = singleRunId
  const project = { id: projectId, name: '隔离测试项目', code: 'fixture', status: 'active' }
  const task = {
    id: 'fixture-task', projectId, name: '隔离测试任务', status: 'completed', runIds: [runId],
    executionConfig: { executionTarget: 'carla-gateway' }, scenarioVersionId: 'fixture-version',
    aggregation: { outcome: 'completed', runs: [{ runId, state: 'COMPLETED', dataStatus: 'complete' }],
      summary: { total: 1, completed: 1, failed: 0, running: 0, unknown: 0 } },
  }
  const records = {
    'capability-registry': archive.simulationSnapshot.capabilityRegistry,
    'cloud-control/readiness': { ready: false, reason: '离线演练，未接入四车服务' },
    'scenarios/fixture-scene/versions': { versions: [{ id: 'fixture-version', scenarioId: 'fixture-scene',
      version: 'v1', validationStatus: 'valid', snapshot: { schemaVersion: 'carla-native-bind-existing/1.0',
        map: archive.simulationSnapshot.map } }] },
    projects: { projects: [project] }, 'projects/fixture-project': { ...project, testTaskCount: 1, testPlanCount: 0, scenarioCount: 1 },
    'test-plans': { testPlans: [] }, 'test-tasks': { testTasks: [task] },
    scenarios: { scenarios: [{ id: 'fixture-scene', name: '离线场景测试', code: 'fixture' }] },
    algorithms: { algorithms: [] }, resources: { resources: [] },
    'evaluation-rules': { evaluationRules: [] }, metrics: { metrics: [] },
    evaluations: { evaluations: url.searchParams.get('runId') !== singleRunId ? [] : [{
      id: 'fixture-eval', runId, taskId: task.id, ruleVersion: 'fixture', status: 'completed', verdict: 'inconclusive',
      counts: { passed: 0, failed: 0, inconclusive: 1 }, metrics: [], completeness: {},
      configNotes: ['离线浏览器测试，无生产验收结论'], createdAt: '离线测试',
    }] },
    'data-center/catalog': { entries: [], total: 0 }, 'data-center/overview': { counts: {}, total: 0 },
    'data-center/archive-policies': { archivePolicies: [] }, 'data-center/archives': { archives: [], total: 0 },
    'data-center/exports': { exports: [], total: 0 }, users: { users: [] }, 'audit-logs': { auditLogs: [], total: 0 },
  }
  return records[url.pathname.replace(/^\/api\/v1\//, '')]
}

async function main() {
  const { build } = await import('vite')
  const built = await build({ root: path.resolve(__dirname, '..'), logLevel: 'error',
    configFile: path.resolve(__dirname, '../vite.platform.config.ts'),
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
    async function trafficMenu(fleet) {
      const deck = page.getByTestId('bench-deck')
      await deck.getByLabel('测试模式').selectOption(fleet ? 'multi-vut' : 'single-ai')
      await deck.getByRole('button', { name: '同场交通模板' }).click()
      const dialog = page.getByRole('dialog')
      const editor = dialog.getByTestId('traffic-editor')
      const toggle = editor.getByRole('checkbox', { name: '启用同场交通' })
      await editor.waitFor()
      if (fleet) await dialog.getByText('离线演练，未接入四车服务', { exact: true }).waitFor()
      assert.equal(await toggle.isChecked(), false)
      assert.equal(await toggle.isDisabled(), true)
      assert.equal(await editor.getByLabel('目标速度', { exact: true }).isDisabled(), true)
      assert.equal(await editor.getByText(/以 V1 为基准/).count(), fleet ? 1 : 0)
      for (const [name, blueprint, count] of [['逆行', 'vehicle.nissan.patrol', 1], ['行人横穿', 'walker.pedestrian.0015', 1],
        ['跟车制动', 'vehicle.tesla.model3', 1], ['混合交通', 'vehicle.tesla.model3', 4]]) {
        const button = editor.getByRole('button', { name, exact: true })
        await button.click()
        assert.equal(await button.getAttribute('aria-pressed'), 'true')
        assert.equal(await editor.locator('legend').innerText(), 'npc-1 · ' + blueprint)
        assert.equal(await editor.getByRole('button', { name: /^npc-/ }).count(), count)
      }
      if (!fleet) {
        await editor.getByRole('button', { name: /选择原生场景/ }).click()
        await dialog.getByLabel('场景', { exact: true }).selectOption('fixture-scene')
        await dialog.getByLabel('已校验版本', { exact: true }).selectOption('fixture-version')
        await dialog.getByRole('button', { name: '同场交通', exact: true }).click()
        await toggle.check()
        await editor.getByRole('button', { name: 'npc-2 · 行人' }).click()
        assert.equal(await editor.getByLabel('参与者行为', { exact: true }).inputValue(), 'cross')
        await editor.getByLabel('目标速度', { exact: true }).fill('2.6')
        await dialog.getByText(/npc-2 目标速度应为/).waitFor()
        assert.equal(await dialog.getByRole('button', { name: '预览草稿' }).isDisabled(), true)
        await editor.getByLabel('目标速度', { exact: true }).fill('1.2')
        await dialog.getByText(/npc-2 目标速度应为/).waitFor({ state: 'hidden' })
      }
      assert.equal(await dialog.getByTestId('traffic-evidence').count(), 0)
      await dialog.getByRole('button', { name: '取消', exact: true }).click()
      await dialog.waitFor({ state: 'hidden' })
    }
    async function readTimeline(parent, fleet) {
      const timeline = parent.getByTestId('run-timeline')
      const button = timeline.getByRole('button', { name: /统一 Run 时间线/ })
      await button.click()
      const table = timeline.getByRole('table', { name: '逐帧事件与告警' })
      const controls = timeline.getByTestId('run-frame-control')
      await table.waitFor()
      assert.equal(await table.locator('tbody tr').count(), fleet ? 25 : 1)
      if (fleet) {
        const conflict = table.getByRole('row').filter({ hasText: 'V2.injection.conflict' })
        assert.match(await conflict.innerText(), /V1\.V2\.conflict/)
        await conflict.getByRole('button', { name: /控制量/ }).click()
        const controlTable = controls.getByRole('table', { name: '逐车调度指令与原生回读' })
        await controlTable.waitFor()
        assert.equal(await controlTable.getByText('停车', { exact: true }).count(), 4)
        assert.equal(await controlTable.getByText('已确认', { exact: true }).count(), 4)
        assert.equal(await controlTable.getByText('0.00000 / 1.00000 / 0.00000', { exact: true }).count(), 8)
        await timeline.getByRole('button', { name: '下一段' }).click()
        await timeline.getByText(/26–50 \/ 240 帧/).waitFor()
        await controls.waitFor({ state: 'hidden' })
        assert.equal(await table.locator('tbody tr').first().locator('td').first().innerText(), '26')
      } else {
        await table.getByText('离线测试事件', { exact: true }).waitFor()
        await table.getByText('离线测试告警', { exact: true }).waitFor()
        await table.getByRole('button', { name: '查看帧 101 控制量' }).click()
        await controls.getByText(/外部下发指令.*0\.25000 \/ 0\.00000 \/ -0\.40000/).waitFor()
        await controls.getByText(/缺少原生执行器回读/).waitFor()
      }
      await button.click()
      await table.waitFor({ state: 'hidden' })
    }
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
      await trafficMenu(false)
      await trafficMenu(true)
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
      await page.goto(origin + '/reports?runId=' + singleRunId)
      await readTimeline(page.getByTestId('evaluation-detail'), false)
      await layout(labels[4])
      await page.goto(origin + '/reports?mode=multi-vut&runId=' + archive.runId)
      const report = page.getByTestId('fleet-report')
      const steps = report.getByLabel('回放执行步')
      await steps.selectOption('5')
      await report.getByText(/本步告警.*V1\.V2\.conflict/).waitFor()
      assert.equal(await report.locator('tbody tr').count(), 4)
      assert.equal(await report.getByText('已确认', { exact: true }).count(), 4)
      await report.getByText('确认 960', { exact: true }).waitFor()
      await readTimeline(report, true)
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
      console.log('PASS navigation, traffic templates, both Run timelines and frame controls', width, height)
    }
    assert.ok(reads.includes('/api/v1/test-tasks?projectId=fixture-project'))
    assert.ok(reads.some(raw => raw.includes('/data-center/catalog?') && raw.includes('runId=fixture-run')))
    assert.ok(reads.includes('/api/v1/runs/' + archive.runId + '/timeline?offset=25&limit=25'))
    assert.ok(reads.includes('/api/v1/runs/' + singleRunId + '/timeline?offset=0&limit=25'))
    assert.equal(reads.filter(r => r === '/api/v1/runs/' + singleRunId + '/frames/101').length, 2)
    assert.equal(reads.filter(r => r === '/api/v1/runs/' + archive.runId + '/frames/' + archive.frames[5].frame).length, 2)
    assert.deepEqual(failures, [])
    console.log('PASS isolated navigation fixtures, no external requests or commands')
  } finally {
    await browser.close()
  }
}
main().catch(error => { console.error(error); process.exitCode = 1 })
