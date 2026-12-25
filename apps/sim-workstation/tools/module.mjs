import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { dirname, isAbsolute, relative, resolve, sep } from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const application = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const modules = resolve(application, 'src/modules')

export function runModuleCommand(id, argv = []) {
  if (!/^[a-z][a-z0-9-]*$/.test(id)) throw new Error('Invalid module identifier')
  const directory = resolve(modules, id)
  const manifest = JSON.parse(readFileSync(resolve(directory, 'module.json'), 'utf8'))
  const ownedPaths = [manifest.api, manifest.contracts, manifest.business,
    ...manifest.businessDirectories, manifest.tests, manifest.deploy]
  for (const owned of ownedPaths) {
    if (typeof owned !== 'string' || isAbsolute(owned)) throw new Error('Module paths must be relative')
    const target = resolve(directory, owned)
    const inside = relative(directory, target)
    if (inside.startsWith('..') || isAbsolute(inside) || !existsSync(target)) {
      throw new Error(`Missing or unowned module path: ${owned}`)
    }
  }
  if (manifest.id !== id || manifest.deployment.mode !== 'platform-hosted') {
    throw new Error('Module identity or existing host configuration is invalid')
  }

  const [command = 'check', ...extra] = argv
  function run(script, args) {
    const child = spawnSync(process.execPath, [resolve(application, script), ...args], {
      cwd: application, stdio: 'inherit', env: process.env,
    })
    if (child.error) throw child.error
    if (child.status !== 0) process.exit(child.status ?? 1)
  }
  if (command === 'check') {
    console.log(JSON.stringify({ module: id, api: manifest.api, contracts: manifest.contracts,
      tests: manifest.tests, deployment: manifest.deployment, validated: true }))
  } else if (command === 'test') {
    const tests = readdirSync(directory, { recursive: true }).filter(name => name.endsWith('.test.ts'))
    const includes = manifest.testDiscovery.hostIntegration ?? []
    if (!tests.length && !includes.length) throw new Error(`${id} has no configured behavior verification`)
    run('node_modules/vitest/vitest.mjs', ['run', ...(tests.length ? [`src/modules/${id}`] : []), ...includes, ...extra])
  } else if (command === 'typecheck') {
    run('node_modules/vue-tsc/bin/vue-tsc.js', ['--noEmit', ...extra])
  } else if (command === 'build') {
    const destination = argv[argv.indexOf('--outDir') + 1]
    if (!argv.includes('--outDir') || !destination || destination.startsWith('--')) {
      throw new Error('Build requires --outDir <isolated directory>; existing dist must remain intact')
    }
    const output = resolve(application, destination)
    const isolatedRoot = resolve(application, '.module-builds')
    if (!output.startsWith(isolatedRoot + sep) || existsSync(output)) {
      throw new Error('Use a new directory under apps/sim-workstation/.module-builds/')
    }
    run('node_modules/vue-tsc/bin/vue-tsc.js', ['--noEmit'])
    run('node_modules/vite/bin/vite.js', ['build', '--config', 'vite.platform.config.ts', ...extra])
  } else {
    throw new Error('Supported commands: check, test, typecheck, build --outDir <directory>')
  }
}
