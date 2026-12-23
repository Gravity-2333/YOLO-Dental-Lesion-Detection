import { readFileSync, readdirSync, existsSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'
import { parse } from '@vue/compiler-sfc'

const root = fileURLToPath(new URL('../src/', import.meta.url))
const files = []
function collect(directory) {
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const full = path.join(directory, entry.name)
    if (entry.isDirectory()) collect(full)
    else if (/\.(ts|vue)$/.test(entry.name) && !entry.name.endsWith('.d.ts')) files.push(full)
  }
}
collect(root)
const graph = new Map()
const errors = []
const relative = (file) => path.relative(root, file).replaceAll('\\', '/')
for (const file of files) {
  const source = readFileSync(file, 'utf8')
  const descriptor = file.endsWith('.vue') ? parse(source).descriptor : null
  const script = descriptor
    ? [descriptor.script?.content, descriptor.scriptSetup?.content].filter(Boolean).join('\n')
    : source
  const ast = ts.createSourceFile(file, script, ts.ScriptTarget.Latest, true)
  const imports = []
  function visit(node) {
    if (
      (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) &&
      node.moduleSpecifier &&
      ts.isStringLiteral(node.moduleSpecifier)
    )
      imports.push(node.moduleSpecifier.text)
    if (
      ts.isCallExpression(node) &&
      node.expression.kind === ts.SyntaxKind.ImportKeyword &&
      node.arguments[0] &&
      ts.isStringLiteral(node.arguments[0])
    )
      imports.push(node.arguments[0].text)
    ts.forEachChild(node, visit)
  }
  visit(ast)
  const edges = []
  for (const specifier of imports) {
    if (!specifier.startsWith('.') && !specifier.startsWith('@/')) continue
    const candidate = specifier.startsWith('@/')
      ? path.join(root, specifier.slice(2))
      : path.resolve(path.dirname(file), specifier)
    const resolved = [
      candidate,
      `${candidate}.ts`,
      `${candidate}.vue`,
      path.join(candidate, 'index.ts'),
    ].find((value) => existsSync(value) && files.includes(value))
    if (!resolved) {
      if (!/\.(css|json)$/.test(candidate) && !existsSync(`${candidate}.d.ts`))
        errors.push(`${relative(file)}: unresolved ${specifier}`)
      continue
    }
    const from = relative(file).split('/')
    const to = relative(resolved).split('/')
    if (from[0] === 'shared' && to[0] !== 'shared')
      errors.push(`${relative(file)}: shared imports ${relative(resolved)}`)
    if (from[0] === 'features' && to[0] === 'features' && from[1] !== to[1] && to.length > 3)
      errors.push(`${relative(file)}: cross-feature deep import ${relative(resolved)}`)
    edges.push(resolved)
  }
  graph.set(file, edges)
}
const visited = new Set()
const active = new Set()
function walk(file, chain) {
  if (active.has(file)) {
    errors.push(`cycle: ${[...chain, file].map(relative).join(' → ')}`)
    return
  }
  if (visited.has(file)) return
  active.add(file)
  for (const edge of graph.get(file) ?? []) walk(edge, [...chain, file])
  active.delete(file)
  visited.add(file)
}
for (const file of files) walk(file, [])
if (errors.length) {
  console.error(errors.join('\n'))
  process.exit(1)
}
console.log(`Import boundaries and cycles: ${files.length} source files checked`)
