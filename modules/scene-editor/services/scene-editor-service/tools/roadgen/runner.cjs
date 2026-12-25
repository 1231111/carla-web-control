// Trusted generator only. The only caller input is JSON data, never a script or path.
'use strict'
const fs = require('node:fs')
const path = require('node:path')
const { createHash } = require('node:crypto')
const lock = require('./upstream-lock.json')
const mode = process.argv[2]
const home = process.argv[3]
let initialized = false

function verify(file, expected) {
  const target = path.join(home, file)
  if (!fs.existsSync(target) || fs.realpathSync(target) !== target ||
      createHash('sha256').update(fs.readFileSync(target)).digest('hex') !== expected) {
    throw Error('工具文件与版本锁不一致 ' + file)
  }
}

async function main() {
  if (!['--probe', '--generate'].includes(mode) || !home || !path.isAbsolute(home) || process.argv.length !== 4) {
    throw Error('固定道路工具模式和安装目录无效')
  }
  const wheel = 'wheel/' + lock.wheel.file
  verify(wheel, lock.wheel.sha256)
  for (const [file, digest] of Object.entries(lock.runtimeFiles)) verify(file, digest)
  const lib = path.join(home, 'node_modules', 'pyodide')
  const { loadPyodide } = require(path.join(lib, 'pyodide.js'))
  const py = await loadPyodide({ indexURL: lib + path.sep })
  if (py.version !== lock.pyodide) throw Error('Pyodide 版本不符')
  // Pyodide parses a wheel's package name using URL separators on every OS.
  const installed = await py.loadPackage(path.join(home, wheel).split(path.sep).join('/'))
  if (!installed.some(p => p.name === 'roadgen')) throw Error('安装 roadgen 失败')
  if (py.runPython('import roadgen; roadgen.__version__') !== lock.roadgenRuntime) {
    throw Error('roadgen 版本不符')
  }
  initialized = true
  process.stdout.write(JSON.stringify({ node: process.version, pyodide: py.version,
    roadgen: py.runPython('roadgen.__version__') }) + '\n')
  if (mode === '--probe') {
    return
  }
  const input = fs.readFileSync('parameters.json')
  if (!input.length || input.length > 65536) throw Error('道路参数长度超出限制')
  py.FS.writeFile('parameters.json', input)
  py.runPython(fs.readFileSync(path.join(__dirname, 'generate.py'), 'utf8'))
  if (py.FS.analyzePath('rejected.txt').exists) {
    fs.writeFileSync('rejected.txt', py.FS.readFile('rejected.txt'), { flag: 'wx' })
    process.exitCode = 2
    return
  }
  fs.writeFileSync('network.xodr', py.FS.readFile('network.xodr'), { flag: 'wx' })
}

main().catch(error => {
  console.error(String(error).slice(-2048))
  process.exitCode = initialized ? 1 : 3
})
