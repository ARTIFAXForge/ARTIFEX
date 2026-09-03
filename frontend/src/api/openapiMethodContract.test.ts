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
const knownAbsentOperations = new Set<string>()

function decidedOperations(
  operations: string[],
  reason: string,
): [string, string][] {
  return operations.map((operation) => [operation, reason])
}

/**
 * OpenAPI operations that deliberately have no browser client. The key includes
 * the method so a GET and POST on the same path cannot hide each other.
 */
const unwiredOperations = new Map<string, string>([
  ...decidedOperations(
    [
      'GET /dev/evidence/{workspace_id}/{evidence_id}',
      'GET /dev/graphrag/{workspace_id}/graph',
      'GET /dev/graphrag/{workspace_id}/entities/{entity_id}',
      'GET /dev/graphrag/{workspace_id}/entities/{entity_id}/provenance',
      'GET /dev/graphrag/{workspace_id}/relationships/{relationship_id}',
      'GET /dev/graphrag/{workspace_id}/relationships/{relationship_id}/provenance',
      'POST /dev/graphrag/{workspace_id}/query',
      'POST /internal/evidence/debug/search',
    ],
    '开发态与内部调试操作按路径传 workspace_id，不面向工作区产品用户。',
  ),
  ...decidedOperations(
    ['POST /evidence/search', 'GET /evidence/{evidence_id}'],
    '证据从 JD 质量、图谱节点和匹配报告等宿主就地下钻，不提供独立全局检索产品。',
  ),
  ...decidedOperations(
    [
      'POST /jobs/{job_id}/evolution/analyze',
      'GET /jobs/{job_id}/evolution/latest',
      'POST /jobs/{job_id}/evolution/{evolution_id}/approve',
      'GET /jobs/{job_id}/evolution/supplements/{supplement_run_id}',
    ],
    '逐项岗位演化裁决需要岗位详情上下文；当前对话式 Agent 页面不承载这套多步界面。',
  ),
  ...decidedOperations(
    [
      'GET /dashboard/role-growth-by-source',
      'GET /dashboard/posting-trend',
    ],
    '原「岗位动态」页已下线，且这两条操作与当前 Dashboard 的去重口径不同。',
  ),
  ...decidedOperations(
    ['GET /auth/sso/{provider}/callback'],
    '这是第三方提供方的浏览器重定向目标，由后端校验 state/nonce 并 302 回前端，不能 fetch。',
  ),
  ...decidedOperations(
    ['GET /auth/me/avatar'],
    '头像地址由 /auth/me 返回并直接交给同源 img 加载；浏览器负责 Cookie、缓存和 ETag，不另包一层 fetch 客户端。',
  ),
  ...decidedOperations(
    [
      'GET /job-source-bindings/{binding_id}/locators',
      'POST /job-source-bindings/{binding_id}/resolve-locator',
    ],
    'Locator 排查属于采集管道内部实现；产品只暴露数据源配置、运行与结果。',
  ),
  ...decidedOperations(
    ['GET /resumes/{resume_id}/progress'],
    '解析工作台读取聚合队列及进度，逐份轮询会重复能力并放大请求数。',
  ),
  ...decidedOperations(
    [
      'GET /organizations/{organization_id}',
      'GET /organizations/{organization_id}/workspaces',
    ],
    'Organization 列表已经按当前用户权限返回完整 OrganizationData 与同一组可访问工作区；设置弹窗复用刚加载的列表对象，避免重复请求。',
  ),
  ...decidedOperations(
    [
      'POST /resume-skills/{resume_skill_id}/archive',
      'POST /resume-skills/{resume_skill_id}/unarchive',
    ],
    '当前产品只在简历粒度归档；技能条目由解析结果与人工确认共同管理。',
  ),
  ...decidedOperations(
    [
      'POST /learning-paths',
      'GET /learning-paths/{learning_path_id}',
      'GET /learning-paths/{learning_path_id}/progress',
      'POST /learning-paths/{learning_path_id}/progress-events',
      'GET /matches/{match_id}/learning-path',
    ],
    '当前范围到匹配报告内的三阶段学习路径规划；独立资源和进度打卡属于后续运营能力。',
  ),
  ...decidedOperations(
    ['POST /evaluation/datasets'],
    '不可变评测集由受控后端/离线注册流程写入；页面只选择已登记数据集并运行评测。',
  ),
])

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

/**
 * 每个 operation 声明的 query 参数名。三种来源都收：operation 内联的 `- name: x` +
 * `in: query`；`$ref: "#/components/parameters/X"`（只保留 in: query 的组件）；
 * 以及路径级 `parameters:`（对该路径全部方法生效）。和 readSpecOperations 一样按行解析，
 * 依赖 openapi.yaml 固定的两空格缩进。
 */
function readSpecQueryParameters(): Map<string, Set<string>> {
  const lines = readFileSync(specPath, 'utf8').split(/\r?\n/)

  const componentQueryNames = new Map<string, string | null>()
  let inComponents = false
  let componentName: string | null = null
  let component: { name: string | null; location: string | null } | null = null
  const commitComponent = (): void => {
    if (componentName && component) {
      componentQueryNames.set(
        componentName,
        component.location === 'query' ? component.name : null,
      )
    }
    componentName = null
    component = null
  }
  for (const line of lines) {
    if (/^ {2}parameters:\s*$/.test(line)) {
      inComponents = true
      continue
    }
    if (!inComponents) continue
    if (/^ {2}\S/.test(line)) {
      commitComponent()
      inComponents = false
      continue
    }
    const name = /^ {4}([A-Za-z0-9_]+):\s*$/.exec(line)?.[1]
    if (name) {
      commitComponent()
      componentName = name
      component = { name: null, location: null }
      continue
    }
    const paramName = /^ {6}name: (\S+)\s*$/.exec(line)?.[1]
    if (paramName && component) component.name = paramName
    const location = /^ {6}in: (\S+)\s*$/.exec(line)?.[1]
    if (location && component) component.location = location
  }
  commitComponent()

  const byOperation = new Map<string, Set<string>>()
  const byPath = new Map<string, Set<string>>()
  let currentPath: string | null = null
  let currentMethod: string | null = null
  let parameterIndent: number | null = null
  let pending: { name: string | null; location: string | null } | null = null
  const target = (): Set<string> | null => {
    if (!currentPath) return null
    const key = currentMethod ? `${currentMethod} ${currentPath}` : currentPath
    const store = currentMethod ? byOperation : byPath
    if (!store.has(key)) store.set(key, new Set())
    return store.get(key) ?? null
  }
  const commitPending = (): void => {
    if (pending?.name && pending.location === 'query') target()?.add(pending.name)
    pending = null
  }
  for (const line of lines) {
    const path = /^ {2}(\/\S*):\s*$/.exec(line)?.[1]
    if (path) {
      commitPending()
      currentPath = path
      currentMethod = null
      parameterIndent = null
      continue
    }
    const method = /^ {4}(get|post|put|patch|delete):\s*$/.exec(line)?.[1]
    if (method) {
      commitPending()
      currentMethod = method.toUpperCase()
      parameterIndent = null
      target()
      continue
    }
    if (!currentPath) continue
    const opening = /^( {4}| {6})parameters:\s*$/.exec(line)?.[1]
    if (opening) {
      commitPending()
      parameterIndent = opening.length
      continue
    }
    if (parameterIndent === null) continue
    const indent = /^( *)\S/.exec(line)?.[1]?.length ?? Number.POSITIVE_INFINITY
    if (indent <= parameterIndent) {
      commitPending()
      parameterIndent = null
      continue
    }
    const itemIndent = ' '.repeat(parameterIndent + 2)
    const ref = new RegExp(`^${itemIndent}- \\$ref: "#/components/parameters/([A-Za-z0-9_]+)"\\s*$`).exec(line)?.[1]
    if (ref) {
      commitPending()
      const name = componentQueryNames.get(ref)
      if (name) pending = { name, location: 'query' }
      continue
    }
    const inlineName = new RegExp(`^${itemIndent}- name: (\\S+)\\s*$`).exec(line)?.[1]
    if (inlineName) {
      commitPending()
      pending = { name: inlineName, location: null }
      continue
    }
    const location = new RegExp(`^${itemIndent}  in: (\\S+)\\s*$`).exec(line)?.[1]
    if (location && pending) pending.location = location
  }
  commitPending()

  for (const [path, names] of byPath) {
    for (const [key, declared] of byOperation) {
      if (key.slice(key.indexOf(' ') + 1) === path) names.forEach((name) => declared.add(name))
    }
  }
  return byOperation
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
  /** 该调用静态可见的 query 参数名：路径字面量里的 `?a=…&b=…`，以及同一函数内
   *  `new URLSearchParams({…})` 的键和 `<URLSearchParams>.set/append('k', …)` 的字面量键。 */
  queryKeys: string[]
}

function requestOperationKey(operation: Pick<RequestOperation, 'path' | 'method'>): string {
  return `${operation.method} ${operation.path}`
}

function collectRequestOperations(
  file: string,
  sourceFile: ts.SourceFile,
  checker: ts.TypeChecker,
): {
  apiCallCount: number
  operations: RequestOperation[]
  invalidMethods: string[]
} {
  const source = sourceFile.text
  if (!/from\s+'[^']*api\/client(?:\.ts)?'/.test(source)) {
    return { apiCallCount: 0, operations: [], invalidMethods: [] }
  }

  const resolveDeclaration = (
    identifier: ts.Identifier,
  ): ts.Declaration | null => {
    let symbol = checker.getSymbolAtLocation(identifier)
    if (!symbol) return null
    if (symbol.flags & ts.SymbolFlags.Alias) {
      try {
        symbol = checker.getAliasedSymbol(symbol)
      } catch {
        return null
      }
    }
    return symbol.valueDeclaration ?? symbol.declarations?.[0] ?? null
  }

  // 路径经 `buildXxxPath(...)` 之类的辅助函数拼出来时，query 键也在那个函数里；
  // render 每内联一个函数就记下来，扫 query 键时连同这些函数体一起扫。
  const renderedScopes = new Set<ts.Node>()

  const render = (
    expression: ts.Expression | undefined,
    depth = 0,
    seen = new Set<ts.Declaration>(),
    bindings = new Map<ts.Declaration, string>(),
  ): string | null => {
    if (!expression || depth > 20) return null
    if (ts.isStringLiteral(expression) || ts.isNoSubstitutionTemplateLiteral(expression)) {
      return expression.text
    }
    if (ts.isTemplateExpression(expression)) {
      let rendered = expression.head.text
      for (const span of expression.templateSpans) {
        rendered += render(
          span.expression,
          depth + 1,
          seen,
          bindings,
        ) ?? '{p}'
        rendered += span.literal.text
      }
      return rendered
    }
    if (ts.isParenthesizedExpression(expression)) {
      return render(expression.expression, depth + 1, seen, bindings)
    }
    if (ts.isAsExpression(expression) || ts.isSatisfiesExpression(expression)) {
      return render(expression.expression, depth + 1, seen, bindings)
    }
    if (ts.isIdentifier(expression)) {
      const declaration = resolveDeclaration(expression)
      if (declaration && bindings.has(declaration)) {
        return bindings.get(declaration) ?? '{p}'
      }
      if (
        !declaration
        || seen.has(declaration)
        || !ts.isVariableDeclaration(declaration)
        || !declaration.initializer
      ) {
        return '{p}'
      }
      seen.add(declaration)
      const rendered = render(
        declaration.initializer,
        depth + 1,
        seen,
        bindings,
      )
      seen.delete(declaration)
      return rendered
    }
    if (ts.isBinaryExpression(expression) && expression.operatorToken.kind === ts.SyntaxKind.PlusToken) {
      const left = render(expression.left, depth + 1, seen, bindings)
      const right = render(expression.right, depth + 1, seen, bindings)
      return left === null || right === null ? null : left + right
    }
    if (ts.isCallExpression(expression)) {
      if (ts.isIdentifier(expression.expression)) {
        if (expression.expression.text === 'encodeURIComponent') return '{p}'
        const declaration = resolveDeclaration(expression.expression)
        if (!declaration || seen.has(declaration)) return '{p}'

        let fn: ts.FunctionLikeDeclaration | null = null
        if (
          ts.isFunctionDeclaration(declaration)
          || ts.isMethodDeclaration(declaration)
          || ts.isFunctionExpression(declaration)
          || ts.isArrowFunction(declaration)
        ) {
          fn = declaration
        } else if (
          ts.isVariableDeclaration(declaration)
          && declaration.initializer
          && (
            ts.isFunctionExpression(declaration.initializer)
            || ts.isArrowFunction(declaration.initializer)
          )
        ) {
          fn = declaration.initializer
        }

        if (fn) {
          renderedScopes.add(fn)
          const returned = ts.isArrowFunction(fn) && !ts.isBlock(fn.body)
            ? fn.body
            : fn.body && ts.isBlock(fn.body)
              ? fn.body.statements.find(ts.isReturnStatement)?.expression
              : undefined
          if (returned) {
            const nextBindings = new Map(bindings)
            fn.parameters.forEach((parameter, index) => {
              const parameterDeclaration = ts.isIdentifier(parameter.name)
                ? resolveDeclaration(parameter.name) ?? parameter
                : parameter
              nextBindings.set(
                parameterDeclaration,
                render(
                  expression.arguments[index],
                  depth + 1,
                  seen,
                  bindings,
                ) ?? '{p}',
              )
            })
            seen.add(declaration)
            const rendered = render(
              returned,
              depth + 1,
              seen,
              nextBindings,
            )
            seen.delete(declaration)
            return rendered
          }
        }
      }
      return '{p}'
    }
    if (ts.isConditionalExpression(expression)) {
      return render(expression.whenTrue, depth + 1, seen, bindings)
    }
    return '{p}'
  }

  const isSearchParamsDeclaration = (declaration: ts.Declaration | null): boolean =>
    declaration !== null
    && ts.isVariableDeclaration(declaration)
    && declaration.initializer !== undefined
    && ts.isNewExpression(declaration.initializer)
    && ts.isIdentifier(declaration.initializer.expression)
    && declaration.initializer.expression.text === 'URLSearchParams'

  // 同一函数体内静态可见的 query 键：`new URLSearchParams({…})` 的对象键，以及
  // 声明为 URLSearchParams 的变量上 `.set('k', …)` / `.append('k', …)` 的字面量键。
  // 只认 URLSearchParams，避免把 FormData.append('file', …) 当成 query 参数。
  const walkSearchParamKeys = (scope: ts.Node, out: Set<string>): void => {
    const walk = (node: ts.Node): void => {
      if (
        ts.isNewExpression(node)
        && ts.isIdentifier(node.expression)
        && node.expression.text === 'URLSearchParams'
      ) {
        const argument = node.arguments?.[0]
        if (argument && ts.isObjectLiteralExpression(argument)) {
          for (const property of argument.properties) {
            if (
              (ts.isPropertyAssignment(property) || ts.isShorthandPropertyAssignment(property))
              && (ts.isIdentifier(property.name) || ts.isStringLiteral(property.name))
            ) {
              out.add(property.name.text)
            }
          }
        }
      }
      if (
        ts.isCallExpression(node)
        && ts.isPropertyAccessExpression(node.expression)
        && (node.expression.name.text === 'set' || node.expression.name.text === 'append')
        && ts.isIdentifier(node.expression.expression)
        && isSearchParamsDeclaration(resolveDeclaration(node.expression.expression))
      ) {
        const key = node.arguments[0]
        if (key && ts.isStringLiteral(key)) out.add(key.text)
      }
      ts.forEachChild(node, walk)
    }
    walk(scope)
  }

  const collectSearchParamKeys = (call: ts.CallExpression, out: Set<string>): void => {
    let scope: ts.Node = call
    while (scope.parent && !ts.isFunctionLike(scope)) scope = scope.parent
    walkSearchParamKeys(scope, out)
    for (const rendered of renderedScopes) walkSearchParamKeys(rendered, out)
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
      renderedScopes.clear()
      const rendered = first ? render(first) : null
      const path = rendered?.startsWith('/') ? normalisePath(rendered) : null
      const queryKeys = new Set<string>()
      const question = rendered?.indexOf('?') ?? -1
      if (rendered && question >= 0) {
        for (const pair of rendered.slice(question + 1).split('&')) {
          const key = pair.split('=')[0] ?? ''
          if (/^[A-Za-z_]\w*$/.test(key)) queryKeys.add(key)
        }
      }
      collectSearchParamKeys(node, queryKeys)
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
      if (path) {
        operations.push({ path, method, file: relativeFile, line, queryKeys: [...queryKeys] })
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(sourceFile)

  return { apiCallCount, operations, invalidMethods }
}

describe('frontend HTTP methods and the published OpenAPI contract', () => {
  const sources = collectSources(join(frontendRoot, 'src'))
  const program = ts.createProgram(sources, {
    allowImportingTsExtensions: true,
    jsx: ts.JsxEmit.ReactJSX,
    module: ts.ModuleKind.ESNext,
    moduleResolution: ts.ModuleResolutionKind.Bundler,
    noEmit: true,
    skipLibCheck: true,
    target: ts.ScriptTarget.Latest,
  })
  const checker = program.getTypeChecker()
  const collected = sources.map((file) => {
    const sourceFile = program.getSourceFile(file)
    assert.ok(sourceFile, `TypeScript Program 未载入 ${file}`)
    return collectRequestOperations(file, sourceFile, checker)
  })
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

  it('declares every statically resolvable query parameter in the matching OpenAPI operation', () => {
    const specQuery = readSpecQueryParameters()
    const withQuery = operations.filter((operation) => operation.queryKeys.length > 0)
    assert.ok(withQuery.length > 20, `只识别出 ${withQuery.length} 个带 query 参数的请求`)

    const drift: string[] = []
    for (const operation of withQuery) {
      const matched = [...specQuery.entries()].find(([key]) => {
        const separator = key.indexOf(' ')
        return key.slice(0, separator) === operation.method
          && pathsMatch(operation.path, key.slice(separator + 1))
      })
      // 路径或方法本身对不上的，由上面的方法用例负责报告。
      if (!matched) continue
      for (const key of operation.queryKeys) {
        if (!matched[1].has(key)) {
          drift.push(`  ${operation.method} ${operation.path}?${key} ← ${operation.file}:${operation.line}`)
        }
      }
    }

    assert.deepEqual(
      drift,
      [],
      '以下 query 参数前端在用，但 OpenAPI 对应 operation 没有声明：\n'
        + drift.join('\n')
        + '\n路径级契约门禁在 ? 处截断，参数级漂移只有这里能拦住；请补契约或改前端。',
    )
  })

  it('assigns every OpenAPI operation to a frontend call or an exact unwired decision', () => {
    const undecided: string[] = []

    for (const [specPathValue, methods] of spec) {
      for (const method of methods) {
        const key = `${method} ${specPathValue}`
        const isCalled = operations.some((operation) =>
          operation.method === method
          && pathsMatch(operation.path, specPathValue),
        )
        if (!isCalled && !unwiredOperations.has(key)) undecided.push(key)
      }
    }

    assert.deepEqual(
      undecided,
      [],
      '以下 OpenAPI operation 前端既没有调用，也没有登记为刻意不接：\n'
        + undecided.map((operation) => `  ${operation}`).join('\n')
        + '\n新增后端方法时必须接入或写明不接原因；同一路径的其他方法不能替它过关。',
    )
  })

  it('keeps every unwired operation exact, explained, present, and stale-proof', () => {
    const malformed = [...unwiredOperations.entries()]
      .filter(([key, reason]) => !/^(GET|POST|PUT|PATCH|DELETE) \/\S+$/.test(key) || !reason.trim())
      .map(([key]) => key)
    const absent = [...unwiredOperations.keys()].filter((key) => {
      const separator = key.indexOf(' ')
      const method = key.slice(0, separator)
      const path = key.slice(separator + 1)
      return !spec.get(path)?.has(method)
    })
    const stale = [...unwiredOperations.keys()].filter((key) => {
      const separator = key.indexOf(' ')
      const method = key.slice(0, separator)
      const path = key.slice(separator + 1)
      return operations.some((operation) =>
        operation.method === method && pathsMatch(operation.path, path),
      )
    })

    assert.deepEqual(malformed, [], `未接 operation 缺少精确键或原因：${malformed.join(', ')}`)
    assert.deepEqual(absent, [], `未接 operation 已不在 OpenAPI：${absent.join(', ')}`)
    assert.deepEqual(stale, [], `以下 operation 已接入，应移除未接登记：${stale.join(', ')}`)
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
