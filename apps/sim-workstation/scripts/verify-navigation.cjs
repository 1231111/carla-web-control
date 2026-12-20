// Offline browser regression. Bundle in memory and fulfill every request locally.
// PLAYWRIGHT_MODULE may point at an existing installation outside the checkout.
const assert = require('node:assert/strict')
const { createHash } = require('node:crypto')
const path = require('node:path')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const origin = 'https://navigation.test'
// Independent expectations: changing the router must not silently change this contract.
const groups = [
  ['准备考题', [['场景库', '/scenarios'], ['场景编辑', '/scenario-editor']]],
  ['接入考生', [['算法中心', '/algorithms'], ['云控调度', '/cloud-control']]],
  ['配置考场', [['车辆与环境', '/resource-library']]],
  ['开始测试', [['仿真工作站', '/'], ['测试任务', '/tasks']]],
  ['查看成绩', [['测评报告', '/reports'], ['数据中心', '/data-center']]],
  ['平台管理', [['项目', '/projects'], ['资源监控', '/resources'], ['权限审计', '/system'], ['能力注册', '/requirements']]],
]
// All 21 historical entries, plus the standalone workstation bookmark.
// Each has an independent page/content assertion, including the selected merged tab.
const bookmarks = [
  ['仿真工作站', '/', '/', 'dashboard-view'],
  ['实时仿真视口', '/simulation?view=lidar', '/?view=lidar&panel=monitor', 'bench-monitor'],
  ['车辆与动力学', '/vehicles', '/resource-library?tab=vehicle', 'vehicle-readonly-note', '车辆'],
  ['传感器', '/sensors', '/resource-library?tab=sensor', 'resources-new', '传感器'],
  ['道路与环境', '/environments', '/resource-library?tab=environment', 'resources-new', '环境'],
  ['AI 算法接入', '/algorithms', '/algorithms', 'algorithms-panel'],
  ['云控调度', '/cloud-control', '/cloud-control', 'cloud-control-view'],
  ['车辆运行控制', '/closed-loop?runId=fixture-run', '/?runId=fixture-run&panel=control', 'live-carla-controls'],
  ['场景库', '/scenarios', '/scenarios', 'scenarios-panel'],
  ['场景编辑器', '/scenario-editor', '/scenario-editor', 'workstation'],
  ['项目', '/projects', '/projects', 'projects-panel'],
  ['测试计划', '/test-plans?projectId=fixture-project', '/tasks?projectId=fixture-project&tab=plans', 'plans-panel'],
  ['测试任务', '/tasks?projectId=fixture-project', '/tasks?projectId=fixture-project', 'tasks-panel'],
  ['测评报告', '/reports', '/reports', 'evaluation-list-panel'],
  ['测评结果', '/evaluation?runId=fixture-run', '/reports?runId=fixture-run&tab=results', 'evaluation-detail'],
  ['指标定义', '/metrics', '/reports?tab=metrics', 'metrics-panel'],
  ['测评规则', '/evaluation-rules', '/reports?tab=rules', 'rules-panel'],
  ['数据中心', '/data-center?runId=fixture-run', '/data-center?runId=fixture-run', 'data-center-catalog'],
  ['资源监控', '/resources', '/resources', 'monitoring-refresh'],
  ['权限与审计', '/system', '/system', 'system-actor'],
  ['能力注册表', '/requirements', '/requirements', 'tender-requirements-view'],
  ['独立工作站书签', '/sim-workstation?panel=control', '/?panel=control', 'live-carla-controls'],
]
// Render a recorded four-VUT Run offline. No browser operation reaches a real gateway.
const archive = require('../../../docs/verification/cloud-fleet-2026-12-15/extended/conflict.json')
const fleetRoute = '/api/v1/cloud-control/runs/' + archive.runId
// Match execution_preflight.content_hash for this snapshot's sorted, ASCII-escaped JSON.
function snapshotDigest(snapshot) {
  const json = JSON.stringify(snapshot, (_, value) => value && typeof value === 'object' && !Array.isArray(value)
    ? Object.fromEntries(Object.keys(value).sort().map(key => [key, value[key]])) : value)
  const ascii = json.replace(/[^\x00-\x7e]/g, char => '\\u' + char.charCodeAt(0).toString(16).padStart(4, '0'))
  return createHash('sha256').update(ascii).digest('hex')
}
// The historical Run predates mandatory bindings. Test its rejection first.
// For read-only UI coverage, reuse its frames with a separate test-only snapshot.
// These fixture IDs do not represent historical dynamics or production acceptance.
function boundFixtureSnapshot() {
  const { sha256, executionConfig, ...rest } = archive.simulationSnapshot
  assert.equal(snapshotDigest({ ...rest, executionConfig }), sha256, 'historical snapshot checksum')
  const dynamicsBinding = {
    schemaVersion: 'aw-hil.dynamics-binding/1', mode: 'per-vehicle',
    vehicles: ['V1', 'V2', 'V3', 'V4'].map(vehicleKey => ({
      vehicleKey, resourceId: 'fixture-' + vehicleKey, resourceType: 'vehicle', resourceVersion: 1,
    })),
  }
  const snapshot = { ...rest, productionAccepted: false, executionConfig: { ...executionConfig, dynamicsBinding } }
  const digest = snapshotDigest(snapshot)
  assert.notEqual(digest, sha256)
  return { ...snapshot, sha256: digest }
}
const boundSnapshot = boundFixtureSnapshot()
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

function fixture(url, simulationSnapshot) {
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
    const { runId, report, total } = archive
    return { id: runId, runId, simulationSnapshot, taskId: simulationSnapshot.taskId, report,
      state: 'STOPPED', reason: '', completedSteps: total, productionAccepted: false }
  }
  if (url.pathname === fleetRoute + '/replay') {
    const start = Number(url.searchParams.get('offset')), count = Number(url.searchParams.get('limit'))
    return { ...archive, simulationSnapshot, frames: archive.frames.slice(start, start + count) }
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
    // The composer now preselects the first scene. Start it on an unbound draft
    // so both the blocked state and the explicit native-version selection are exercised.
    'scenarios/unbound-scene/versions': { versions: [] },
    'scenarios/fixture-scene/versions': { versions: [{ id: 'fixture-version', scenarioId: 'fixture-scene',
      version: 'v1', validationStatus: 'valid', snapshot: { schemaVersion: 'carla-native-bind-existing/1.0',
        map: archive.simulationSnapshot.map } }] },
    projects: { projects: [project] }, 'projects/fixture-project': { ...project, testTaskCount: 1, testPlanCount: 0, scenarioCount: 1 },
    'test-plans': { testPlans: [] }, 'test-tasks': { testTasks: [task] },
    scenarios: { scenarios: [{ id: 'unbound-scene', name: '未绑定原生场景', code: 'draft' },
      { id: 'fixture-scene', name: '离线场景测试', code: 'fixture' }] },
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
  let fleetSnapshot = archive.simulationSnapshot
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
      const data = fixture(url, fleetSnapshot)
      if (data) return route.fulfill({ json: { code: 0, message: 'isolated fixture', data } })
      return route.fulfill({ status: 503, json: { code: 503, message: '隔离测试，未连接服务' } })
    })
    const page = await context.newPage()
    page.setDefaultTimeout(8500)
    page.on('pageerror', error => failures.push(error.message))
    const sidebar = page.getByTestId('admin-sidebar')
    const tab = name => sidebar.getByRole('link', { name, exact: true })
    async function menu(expanded) {
      const actual = await sidebar.locator('nav section').evaluateAll(sections => sections.map(section => [
        section.querySelector('header strong').textContent,
        section.querySelector('header button').getAttribute('aria-expanded'),
        [...section.querySelectorAll('a')].map(link => [link.ariaLabel, link.getAttribute('href')]),
      ]))
      assert.deepEqual(actual, groups.map(([title, links]) => {
        const open = title !== '平台管理' || expanded
        return [title, String(open), open ? links : []]
      }))
    }
    async function checkBookmarks() {
      assert.equal(new Set(bookmarks.map(([, from]) => new URL(from, origin).pathname)).size, 22)
      for (const [name, from, to, marker, selected] of bookmarks) {
        const input = new URL(from, origin), expected = new URL(to, origin)
        for (const url of [input, expected]) {
          url.searchParams.set('bookmark', 'stage-0')
          url.hash = '#preserved'
        }
        await page.goto(input.href)
        await page.getByTestId(marker).waitFor()
        const actual = new URL(page.url())
        assert.equal(actual.origin + actual.pathname, origin + expected.pathname, name)
        assert.deepEqual([...actual.searchParams].sort(), [...expected.searchParams].sort(), name)
        assert.equal(actual.hash, expected.hash, name)
        if (selected) await page.getByRole('tab', { name: selected, exact: true, selected: true }).waitFor()
        if (expected.pathname === '/scenario-editor') {
          assert.equal(await sidebar.count(), 0)
        } else {
          const [title] = groups.flatMap(([, links]) => links).find(([, href]) => href === expected.pathname)
          await layout(title)
        }
      }
    }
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
          hidden: [...document.querySelectorAll('.nav-item, .admin-header button, .module-toggle')]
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
      const system = sidebar.getByTestId('module-toggle-system')
      await menu(false)
      await system.click()
      await menu(true)
      await system.click()
      await menu(false)
      await layout('仿真工作站')
      await trafficMenu(false)
      await trafficMenu(true)
      await layout('仿真工作站')
      await tab('测试任务').click()
      await page.getByTestId('tasks-panel').waitFor()
      await layout('测试任务')
      await page.getByTestId('tasks-projects').click()
      await page.getByTestId('projects-panel').getByText('隔离测试项目', { exact: true }).click()
      await page.getByTestId('project-tasks').click()
      await page.waitForURL('**/tasks?projectId=fixture-project')
      await page.getByTestId('tasks-panel').getByText('隔离测试任务', { exact: true }).click()
      const detail = page.getByTestId('tasks-detail')
      const raw = detail.getByRole('link', { name: '原始数据', exact: true })
      assert.equal(await raw.getAttribute('href'), '/data-center?runId=fixture-run')
      assert.equal(await detail.getByRole('link', { name: '测评报告', exact: true }).getAttribute('href'), '/reports?runId=fixture-run')
      await raw.click()
      await page.getByTestId('data-center-catalog').waitFor()
      assert.equal(await page.getByTestId('data-next-report').getAttribute('href'), '/reports?runId=fixture-run')
      await layout('数据中心')
      await page.getByTestId('data-next-report').click()
      await page.getByTestId('evaluation-detail').waitFor()
      await layout('测评报告')
      await tab('场景库').click()
      await tab('场景编辑').waitFor()
      await layout('场景库')
      await tab('算法中心').click()
      await layout('算法中心')
      await tab('云控调度').click()
      await page.getByTestId('cloud-control-view').waitFor()
      await layout('云控调度')
      await tab('测评报告').click()
      await layout('测评报告')
      await system.click()
      await tab('能力注册').waitFor()
      await tab('权限审计').click()
      await page.waitForURL('**/system')
      await layout('权限审计')
      await system.click()
      await page.goto(origin + '/reports?runId=' + singleRunId)
      await readTimeline(page.getByTestId('evaluation-detail'), false)
      await layout('测评报告')
      fleetSnapshot = archive.simulationSnapshot
      const beforeRead = reads.length
      await page.goto(origin + '/reports?mode=multi-vut&runId=' + archive.runId)
      const report = page.getByTestId('fleet-report')
      const rejected = page.getByTestId('fleet-control').getByRole('alert').filter({ hasText: '未绑定动力学档案' })
      await rejected.waitFor()
      assert.equal(await report.count(), 0)
      assert.equal(await page.getByTestId('fleet-start').count(), 0)
      assert.deepEqual(reads.slice(beforeRead).filter(url => url.startsWith(fleetRoute)), [fleetRoute])
      fleetSnapshot = boundSnapshot
      await rejected.getByRole('button', { name: '重读记录' }).click()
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
      await layout('测评报告')
      await checkBookmarks()
      await page.getByRole('link', { name: '收起运行控制', exact: true }).click()
      await page.getByTestId('live-carla-controls').waitFor({ state: 'hidden' })
      assert.equal(new URL(page.url()).searchParams.has('panel'), false)
      console.log('PASS 21 historical entries + workstation bookmark, traffic templates, legacy Run rejection, offline bound replay, both Run timelines and frame controls', width, height)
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
