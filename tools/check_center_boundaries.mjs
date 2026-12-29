/** AST lint worker; Python owns git selection and reports the bounded stage scope. */
import { createRequire } from 'node:module'
import { existsSync, readFileSync, readdirSync } from 'node:fs'
import { dirname, posix, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const directory = dirname(fileURLToPath(import.meta.url))
const require = createRequire(resolve(directory, '../apps/sim-workstation/package.json'))
const ts = require('typescript')
const sfc = require('@vue/compiler-sfc')
const postcss = require('postcss')
const modulePrefix = 'apps/sim-workstation/src/modules/'
const sourcePrefix = 'apps/sim-workstation/src/'
const sourceRoots = [sourcePrefix, 'modules/scene-editor/services/scene-editor-service/web/src/']

function owner(path) {
  return path.startsWith(modulePrefix) ? path.slice(modulePrefix.length).split('/')[0] : null
}

function targetPath(path, specifier) {
  if (specifier.startsWith('.')) return posix.normalize(posix.join(posix.dirname(path), specifier))
  if (specifier.startsWith('@/')) return (sourceRoots.find(prefix => path.startsWith(prefix)) ?? sourcePrefix) + specifier.slice(2)
  return null
}

function parseScripts(path, source, errors) {
  if (path.endsWith('.css')) {
    inspectCss(path, source, errors)
    return []
  }
  if (!path.endsWith('.vue')) return [{ content: source, offset: 0, lang: path.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS }]
  const parsed = sfc.parse(source, { filename: path })
  for (const error of parsed.errors) errors.push(`${path}: Vue syntax: ${error.message ?? error}`)
  const descriptor = parsed.descriptor
  if (descriptor.template) {
    // Standalone template compilation does not infer the SFC's script language.
    const typed = descriptor.script?.lang === 'ts' || descriptor.scriptSetup?.lang === 'ts'
    const compiled = sfc.compileTemplate({ source: descriptor.template.content, filename: path, id: 'stage1-lint',
      compilerOptions: { expressionPlugins: typed ? ['typescript'] : [] } })
    for (const error of compiled.errors) errors.push(`${path}: template syntax: ${error.message ?? error}`)
    if (!compiled.errors.length) {
      try { sfc.babelParse(compiled.code, { sourceType: 'module', plugins: typed ? ['typescript'] : [] }) }
      catch (error) { errors.push(`${path}: template syntax: ${error.message}`) }
    }
  }
  for (const style of descriptor.styles) inspectCss(path, style.content, errors)
  return [descriptor.script, descriptor.scriptSetup].filter(Boolean).map(block => ({
    content: block.content, offset: block.loc.start.line - 1,
    lang: block.lang === 'tsx' ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
  }))
}

function inspectCss(path, source, errors) {
  try { postcss.parse(source, { from: path }) }
  catch (error) { errors.push(`${path}:${error.line}: CSS syntax: ${error.reason}`) }
}

function imports(tree) {
  const result = []
  function walk(node) {
    if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier) {
      result.push({ node, value: ts.isStringLiteral(node.moduleSpecifier) ? node.moduleSpecifier.text : null })
    }
    if (ts.isImportEqualsDeclaration(node) && ts.isExternalModuleReference(node.moduleReference)) {
      result.push({ node, value: node.moduleReference.expression?.text ?? null })
    }
    if (ts.isImportTypeNode(node)) {
      result.push({ node, value: ts.isLiteralTypeNode(node.argument) && ts.isStringLiteral(node.argument.literal)
        ? node.argument.literal.text : null })
    }
    if (ts.isCallExpression(node) && (node.expression.kind === ts.SyntaxKind.ImportKeyword
      || ts.isIdentifier(node.expression) && node.expression.text === 'require')) {
      result.push({ node, value: ts.isStringLiteral(node.arguments[0] ?? {}) ? node.arguments[0].text : null })
    }
    ts.forEachChild(node, walk)
  }
  walk(tree)
  return result
}

function inspectScript(path, block, errors, oldImports) {
  const tree = ts.createSourceFile(path, block.content, ts.ScriptTarget.Latest, true, block.lang)
  const line = node => tree.getLineAndCharacterOfPosition(node.getStart(tree)).line + 1 + block.offset
  for (const diagnostic of tree.parseDiagnostics) {
    const at = tree.getLineAndCharacterOfPosition(diagnostic.start ?? 0).line + 1 + block.offset
    errors.push(`${path}:${at}: syntax: ${ts.flattenDiagnosticMessageText(diagnostic.messageText, ' ')}`)
  }
  function walk(node) {
    if (ts.isFunctionLike(node) && node.body) {
      const count = tree.getLineAndCharacterOfPosition(node.end).line - (line(node) - 1 - block.offset) + 1
      if (count > 80) errors.push(`${path}:${line(node)}: function has ${count} lines (max 80)`)
    }
    if (node.kind === ts.SyntaxKind.DebuggerStatement) errors.push(`${path}:${line(node)}: debugger is forbidden`)
    if ((ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node))
      && ts.isIdentifier(node.expression) && node.expression.text === 'console') {
      errors.push(`${path}:${line(node)}: console is forbidden in stage 1 source`)
    }
    ts.forEachChild(node, walk)
  }
  walk(tree)
  for (const imported of imports(tree)) {
    const oldCount = oldImports.get(imported.value) ?? 0
    if (oldCount) { oldImports.set(imported.value, oldCount - 1); continue }
    if (!owner(path)) continue // The host router deliberately assembles public pages.
    if (imported.value === null) {
      errors.push(`${path}:${line(imported.node)}: module import must use a literal path`)
      continue
    }
    const target = targetPath(path, imported.value)
    if (!target || !owner(target) || owner(target) === owner(path)) continue
    const surface = target.slice(modulePrefix.length + owner(target).length + 1).replace(/\.(ts|js)$/, '')
    if (!['api', 'api/index', 'contracts', 'contracts/index'].includes(surface)) {
      errors.push(`${path}:${line(imported.node)}: use ${owner(target)}'s public api/index or contracts/index: ${imported.value}`)
    }
  }
}

export function inspectFile(file) {
  const errors = []
  const oldImports = new Map()
  if (file.baseline !== null) {
    for (const block of parseScripts(file.path, file.baseline, [])) {
      const tree = ts.createSourceFile(file.path, block.content, ts.ScriptTarget.Latest, true, block.lang)
      for (const imported of imports(tree)) oldImports.set(imported.value, (oldImports.get(imported.value) ?? 0) + 1)
    }
  }
  for (const block of parseScripts(file.path, file.source, errors)) inspectScript(file.path, block, errors, oldImports)
  return errors
}

export function deletedImportErrors(root, deleted = []) {
  const removed = new Set(deleted.filter(path => sourceRoots.some(prefix => path.startsWith(prefix))))
  if (!removed.size) return []
  const errors = []
  const extensions = ['', '.ts', '.tsx', '.vue', '.js', '.mjs', '/index.ts', '/index.js']
  for (const prefix of sourceRoots) {
    const sourceRoot = resolve(root, prefix)
    if (!existsSync(sourceRoot)) continue
    for (const relative of readdirSync(sourceRoot, { recursive: true })) {
      if (!/\.(ts|tsx|vue|js|mjs)$/.test(relative)) continue
      const path = prefix + relative.replaceAll('\\', '/')
      const raw = readFileSync(resolve(root, path), 'utf8')
      const descriptor = path.endsWith('.vue') ? sfc.parse(raw, { filename: path }).descriptor : null
      const blocks = descriptor ? [descriptor.script, descriptor.scriptSetup].filter(Boolean) : [{ content: raw }]
      for (const block of blocks) {
        const tree = ts.createSourceFile(path, block.content, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
        for (const imported of imports(tree)) {
          if (imported.value === null) continue
          const target = targetPath(path, imported.value)
          if (target && extensions.some(extension => removed.has(target + extension))) {
            errors.push(`${path}: live import references a deleted source: ${imported.value}`)
          }
        }
      }
    }
  }
  return errors
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const request = JSON.parse(readFileSync(0, 'utf8'))
  process.stdout.write(JSON.stringify({ errors: [...request.files.flatMap(inspectFile),
    ...deletedImportErrors(request.root, request.deleted)] }))
}
