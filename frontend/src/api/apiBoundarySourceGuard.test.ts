import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, it } from 'node:test'
import ts from 'typescript'

const frontendRoot = join(import.meta.dirname, '..', '..')
const sourceRoot = join(frontendRoot, 'src')

function collectProductionSources(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      if (entry !== 'test') collectProductionSources(full, out)
    } else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) {
      out.push(full)
    }
  }
  return out
}

function relativeSource(file: string): string {
  return relative(frontendRoot, file).replaceAll('\\', '/')
}

function isBrowserGlobal(node: ts.Expression): boolean {
  return ts.isIdentifier(node)
    && ['window', 'globalThis', 'self'].includes(node.text)
}

function isNamedGlobalAccess(node: ts.Expression, name: string): boolean {
  return ts.isPropertyAccessExpression(node)
    && isBrowserGlobal(node.expression)
    && node.name.text === name
}

// Snapshot file contents once. Besides avoiding five full re-reads, this keeps a
// watch-mode run internally consistent if an editor replaces a file atomically.
const productionSources = collectProductionSources(sourceRoot).map((file) => ({
  file,
  source: readFileSync(file, 'utf8'),
}))

describe('production source boundaries', () => {
  it('routes browser HTTP through the shared API client', () => {
    const offenders: string[] = []

    for (const { file, source } of productionSources) {
      const sourceFile = ts.createSourceFile(
        file,
        source,
        ts.ScriptTarget.Latest,
        true,
        file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
      )

      const visit = (node: ts.Node): void => {
        if (
          ts.isCallExpression(node)
          && (
            (ts.isIdentifier(node.expression) && node.expression.text === 'fetch')
            || isNamedGlobalAccess(node.expression, 'fetch')
          )
          && relativeSource(file) !== 'src/api/client.ts'
        ) {
          offenders.push(`${relativeSource(file)}:${sourceFile.getLineAndCharacterOfPosition(node.getStart()).line + 1}`)
        }
        if (
          ts.isNewExpression(node)
          && (
            (ts.isIdentifier(node.expression) && node.expression.text === 'XMLHttpRequest')
            || isNamedGlobalAccess(node.expression, 'XMLHttpRequest')
          )
        ) {
          offenders.push(`${relativeSource(file)}:${sourceFile.getLineAndCharacterOfPosition(node.getStart()).line + 1}`)
        }
        ts.forEachChild(node, visit)
      }
      visit(sourceFile)
    }

    assert.deepEqual(
      offenders,
      [],
      `以下生产模块绕过了 api/client.ts：\n${offenders.join('\n')}`,
    )
  })

  it('keeps the API base path centralized', () => {
    const allowed = new Set([
      'src/api/client.ts',
      'src/features/agent-test/AgentTestPage.tsx',
      'src/features/agent-test/agentTestUtils.ts',
    ])
    const offenders: string[] = []

    for (const { file, source } of productionSources) {
      const relativeFile = relativeSource(file)
      const sourceFile = ts.createSourceFile(
        file,
        source,
        ts.ScriptTarget.Latest,
        true,
        file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
      )
      const visit = (node: ts.Node): void => {
        if (
          (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node))
          && node.text.startsWith('/api/v1')
          && !allowed.has(relativeFile)
        ) {
          offenders.push(`${relativeFile}:${sourceFile.getLineAndCharacterOfPosition(node.getStart()).line + 1}`)
        }
        ts.forEachChild(node, visit)
      }
      visit(sourceFile)
    }

    assert.deepEqual(
      offenders,
      [],
      `功能模块不得重复硬编码 API base path：\n${offenders.join('\n')}`,
    )
  })

  it('does not introduce executable HTML or dynamic-code sinks', () => {
    const offenders: string[] = []

    for (const { file, source } of productionSources) {
      const sourceFile = ts.createSourceFile(
        file,
        source,
        ts.ScriptTarget.Latest,
        true,
        file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
      )
      const report = (node: ts.Node, sink: string): void => {
        const line = sourceFile.getLineAndCharacterOfPosition(node.getStart()).line + 1
        offenders.push(`${relativeSource(file)}:${line} (${sink})`)
      }
      const visit = (node: ts.Node): void => {
        if (
          ts.isJsxAttribute(node)
          && ts.isIdentifier(node.name)
          && node.name.text === 'dangerouslySetInnerHTML'
        ) report(node, 'dangerouslySetInnerHTML')
        if (
          ts.isCallExpression(node)
          && ts.isIdentifier(node.expression)
          && node.expression.text === 'eval'
        ) report(node, 'eval')
        if (
          ts.isNewExpression(node)
          && ts.isIdentifier(node.expression)
          && node.expression.text === 'Function'
        ) report(node, 'new Function')
        if (
          ts.isCallExpression(node)
          && ts.isPropertyAccessExpression(node.expression)
          && ts.isIdentifier(node.expression.expression)
          && node.expression.expression.text === 'document'
          && node.expression.name.text === 'write'
        ) report(node, 'document.write')
        if (
          ts.isBinaryExpression(node)
          && node.operatorToken.kind === ts.SyntaxKind.EqualsToken
          && ts.isPropertyAccessExpression(node.left)
          && ['innerHTML', 'outerHTML'].includes(node.left.name.text)
        ) report(node, node.left.name.text)
        if (
          ts.isCallExpression(node)
          && ts.isPropertyAccessExpression(node.expression)
          && node.expression.name.text === 'insertAdjacentHTML'
        ) report(node, 'insertAdjacentHTML')
        ts.forEachChild(node, visit)
      }
      visit(sourceFile)
    }

    assert.deepEqual(
      offenders,
      [],
      `发现可执行内容注入风险：\n${offenders.join('\n')}`,
    )
  })

  it('keeps direct cookie access inside the auth boundary', () => {
    const offenders: string[] = []

    for (const { file, source } of productionSources) {
      const sourceFile = ts.createSourceFile(
        file,
        source,
        ts.ScriptTarget.Latest,
        true,
        file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
      )
      const visit = (node: ts.Node): void => {
        if (
          ts.isPropertyAccessExpression(node)
          && ts.isIdentifier(node.expression)
          && node.expression.text === 'document'
          && node.name.text === 'cookie'
          && relativeSource(file) !== 'src/features/auth/AuthProvider.tsx'
        ) {
          offenders.push(`${relativeSource(file)}:${sourceFile.getLineAndCharacterOfPosition(node.getStart()).line + 1}`)
        }
        ts.forEachChild(node, visit)
      }
      visit(sourceFile)
    }

    assert.deepEqual(
      offenders,
      [],
      `以下模块越过认证边界直接读取 Cookie：\n${offenders.join('\n')}`,
    )
  })

  it('does not spread hard-coded colors outside intentional render palettes', () => {
    const colorLiteral = /^(?:#[0-9a-f]{3,8}|(?:rgb|hsl)a?\()/i
    const allowedFiles = new Set([
      'src/components/graph/renderer/palette.ts',
      'src/features/marketing/EvidenceFlowCanvas.tsx',
    ])
    const offenders: string[] = []

    for (const { file, source } of productionSources) {
      const relativeFile = relativeSource(file)
      if (allowedFiles.has(relativeFile)) continue
      const sourceFile = ts.createSourceFile(
        file,
        source,
        ts.ScriptTarget.Latest,
        true,
        file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
      )
      const visit = (node: ts.Node): void => {
        if (
          (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node))
          && colorLiteral.test(node.text)
        ) {
          offenders.push(`${relativeFile}:${sourceFile.getLineAndCharacterOfPosition(node.getStart()).line + 1}`)
        }
        ts.forEachChild(node, visit)
      }
      visit(sourceFile)
    }

    assert.deepEqual(
      offenders,
      [],
      `以下模块新增了绕过设计令牌的颜色：\n${offenders.join('\n')}`,
    )
  })
})
