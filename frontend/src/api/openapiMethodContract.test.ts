import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, it } from 'node:test'
import ts from 'typescript'

const frontendRoot = join(import.meta.dirname, '..', '..')
const repoRoot = join(frontendRoot, '..')
const specPath = join(repoRoot, 'contracts', 'api', 'openapi.yaml')
const supportedMethods = new Set(['GET', 'POST', 'PUT', 'PATCH', 'DELETE'])
// Real contract debt, not a general path allowlist. Keep the method in the key so
// a new POST/PATCH on the same path cannot silently inherit this exception.
const knownAbsentOperations = new Set(['GET /jobs/{p}/evidence-quality'])

function collectSources(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) collectSources(full, out)
    else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) out.push(full)
  }
  return out
}

function readSpecOperations(): Map<string, Set<string>> {
  const operations = new Map<string, Set<string>>()
  let currentPath: string | null = null

  for (const line of readFileSync(specPath, 'utf8').split(/\r?\n/)) {
    const path = /^ {2}(\/\S*):\s*$/.exec(line)?.[1]
    if (path) {
      currentPath = path
      operations.set(path, new Set())
      continue
    }
    const method = /^ {4}(get|post|put|patch|delete):\s*$/.exec(line)?.[1]
    if (currentPath && method) operations.get(currentPath)?.add(method.toUpperCase())
  }
  return operations
}

function normalisePath(path: string): string {
  let withoutQuery = path.split('?')[0] ?? path
  for (let index = 1; index < withoutQuery.length; index += 1) {
    if (withoutQuery.startsWith('{p}', index) && withoutQuery[index - 1] !== '/') {
      withoutQuery = withoutQuery.slice(0, index)
      break
    }
  }
  const collapsed = withoutQuery.replace(/\/+$/, '')
  return collapsed || '/'
}

function pathsMatch(requestPath: string, specPathValue: string): boolean {
  const request = requestPath.split('/')
  const spec = specPathValue.split('/')
  if (request.length !== spec.length) return false
  return request.every((segment, index) => {
    const expected = spec[index] ?? ''
    return segment === expected
      || (segment.startsWith('{') && segment.endsWith('}'))
      || (expected.startsWith('{') && expected.endsWith('}'))
  })
}

type RequestOperation = {
  path: string
  method: string
  file: string
  line: number
}

function requestOperationKey(operation: Pick<RequestOperation, 'path' | 'method'>): string {
  return `${operation.method} ${operation.path}`
}

function collectRequestOperations(file: string): {
  apiCallCount: number
  operations: RequestOperation[]
  invalidMethods: string[]
} {
  const source = readFileSync(file, 'utf8')
  if (!/from\s+'[^']*api\/client(?:\.ts)?'/.test(source)) {
    return { apiCallCount: 0, operations: [], invalidMethods: [] }
  }

  const sourceFile = ts.createSourceFile(
    file,
    source,
    ts.ScriptTarget.Latest,
    true,
    file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
  )
  const values = new Map<string, ts.Expression>()
  const functions = new Map<string, ts.FunctionLikeDeclaration>()

  const indexDefinitions = (node: ts.Node): void => {
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer) {
      values.set(node.name.text, node.initializer)
      if (ts.isArrowFunction(node.initializer) || ts.isFunctionExpression(node.initializer)) {
        functions.set(node.name.text, node.initializer)
      }
    }
    if (ts.isFunctionDeclaration(node) && node.name) functions.set(node.name.text, node)
    ts.forEachChild(node, indexDefinitions)
  }
  indexDefinitions(sourceFile)

  const render = (expression: ts.Expression, depth = 0): string | null => {
    if (depth > 8) return null
    if (ts.isStringLiteral(expression) || ts.isNoSubstitutionTemplateLiteral(expression)) {
      return expression.text
    }
    if (ts.isTemplateExpression(expression)) {
      let rendered = expression.head.text
      for (const span of expression.templateSpans) {
        rendered += render(span.expression, depth + 1) ?? '{p}'
        rendered += span.literal.text
      }
      return rendered
    }
    if (ts.isParenthesizedExpression(expression)) return render(expression.expression, depth + 1)
    if (ts.isAsExpression(expression) || ts.isSatisfiesExpression(expression)) {
      return render(expression.expression, depth + 1)
    }
    if (ts.isIdentifier(expression)) {
      const value = values.get(expression.text)
      return value ? render(value, depth + 1) : '{p}'
    }
    if (ts.isBinaryExpression(expression) && expression.operatorToken.kind === ts.SyntaxKind.PlusToken) {
      const left = render(expression.left, depth + 1)
      const right = render(expression.right, depth + 1)
      return left === null || right === null ? null : left + right
    }
    if (ts.isCallExpression(expression)) {
      if (ts.isIdentifier(expression.expression)) {
        if (expression.expression.text === 'encodeURIComponent') return '{p}'
        const fn = functions.get(expression.expression.text)
        if (fn) {
          if (ts.isArrowFunction(fn) && !ts.isBlock(fn.body)) return render(fn.body, depth + 1)
          if (fn.body && ts.isBlock(fn.body)) {
            const returned = fn.body.statements.find(ts.isReturnStatement)?.expression
            if (returned) return render(returned, depth + 1)
          }
        }
      }
      return '{p}'
    }
    if (ts.isConditionalExpression(expression)) return render(expression.whenTrue, depth + 1)
    return '{p}'
  }

  let apiCallCount = 0
  const operations: RequestOperation[] = []
  const invalidMethods: string[] = []
  const relativeFile = relative(repoRoot, file).replaceAll('\\', '/')

  const visit = (node: ts.Node): void => {
    if (
      ts.isCallExpression(node)
      && ts.isIdentifier(node.expression)
      && node.expression.text === 'apiRequest'
    ) {
      apiCallCount += 1
      const first = node.arguments[0]
      const rendered = first ? render(first) : null
      const path = rendered?.startsWith('/') ? normalisePath(rendered) : null
      let method = 'GET'
      const options = node.arguments[1]
      if (options && ts.isObjectLiteralExpression(options)) {
        const methodProperty = options.properties.find((property) =>
          ts.isPropertyAssignment(property)
          && ((ts.isIdentifier(property.name) && property.name.text === 'method')
            || (ts.isStringLiteral(property.name) && property.name.text === 'method')),
        )
        if (methodProperty && ts.isPropertyAssignment(methodProperty)) {
          if (ts.isStringLiteral(methodProperty.initializer)) {
            method = methodProperty.initializer.text.toUpperCase()
          } else {
            method = 'DYNAMIC'
          }
        }
      }
      const line = sourceFile.getLineAndCharacterOfPosition(node.getStart()).line + 1
      if (!supportedMethods.has(method)) invalidMethods.push(`${relativeFile}:${line} (${method})`)
      if (path) operations.push({ path, method, file: relativeFile, line })
    }
    ts.forEachChild(node, visit)
  }
  visit(sourceFile)

  return { apiCallCount, operations, invalidMethods }
}

describe('frontend HTTP methods and the published OpenAPI contract', () => {
  const sources = collectSources(join(frontendRoot, 'src'))
  const collected = sources.map(collectRequestOperations)
  const apiCallCount = collected.reduce((sum, item) => sum + item.apiCallCount, 0)
  const operations = collected.flatMap((item) => item.operations)
  const invalidMethods = collected.flatMap((item) => item.invalidMethods)
  const spec = readSpecOperations()

  it('keeps the method scanner broad enough to fail rather than turn falsely green', () => {
    assert.ok(apiCallCount > 150, `只识别出 ${apiCallCount} 个 apiRequest 调用`)
    assert.ok(operations.length > 100, `只解析出 ${operations.length} 个请求操作`)
    assert.ok(spec.size > 100, `只解析出 ${spec.size} 条 OpenAPI 路径`)
  })

  it('uses only explicit HTTP methods supported by the shared client contract', () => {
    assert.deepEqual(
      invalidMethods,
      [],
      `以下 apiRequest 使用了动态或未知方法：\n${invalidMethods.join('\n')}`,
    )
  })

  it('matches every statically resolvable request method to an OpenAPI operation', () => {
    const mismatches = operations.filter(({ path, method }) => {
      if (knownAbsentOperations.has(`${method} ${path}`)) return false
      return ![...spec.entries()].some(([specPathValue, methods]) =>
        pathsMatch(path, specPathValue) && methods.has(method),
      )
    })

    assert.deepEqual(
      mismatches,
      [],
      '以下请求的路径存在但 HTTP 方法不在 OpenAPI 中：\n'
        + mismatches.map((item) =>
          `  ${item.method} ${item.path} ← ${item.file}:${item.line}`,
        ).join('\n'),
    )
  })

  it('keeps every documented contract-debt exception live, exact and stale-proof', () => {
    const unresolved = operations.filter(({ path, method }) =>
      ![...spec.entries()].some(([specPathValue, methods]) =>
        pathsMatch(path, specPathValue) && methods.has(method),
      ),
    )
    const observedDebt = [...new Set(unresolved.map(requestOperationKey))].sort()
    const documentedDebt = [...knownAbsentOperations].sort()

    assert.deepEqual(
      observedDebt,
      documentedDebt,
      '前端/OpenAPI 缺口清单已经变化：新增缺口必须显式登记；已补齐或已删除的缺口必须移除例外',
    )
  })
})
