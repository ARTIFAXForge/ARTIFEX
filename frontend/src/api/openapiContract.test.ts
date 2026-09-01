/**
 * 前端请求路径与正式 OpenAPI 的漂移门禁。
 *
 * 在这条测试之前，`mockContract.test.ts` 和 `featureApis.test.ts` 都只比对前端和
 * 自家 mock，谁都不读 `contracts/api/openapi.yaml`——前端悄悄打一条契约里不存在
 * 的路径、或者后端改了路径而前端没跟上，本地和 CI 全都是绿的，只有真实部署会 404。
 * 这正是 ENGINEERING_IMPROVEMENT_PLAN 的 FE-P1-01 与 BACKEND_COORDINATION 的 BE-04。
 *
 * 做法是静态扫描：认出所有 `apiRequest` / `resolveApiUrl` 的调用点所在模块，把它们
 * 里面的路径字面量和路径拼接函数展开成模板（`${...}` → `{p}`），再逐条到契约里找
 * 同形路径。这不是类型级证明，但它挡得住最常见的那类漂移，且零依赖、跑得比契约
 * 代码生成便宜得多。
 */
import assert from 'node:assert/strict'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, it } from 'node:test'

const frontendRoot = join(import.meta.dirname, '..', '..')
const repoRoot = join(frontendRoot, '..')
const specPath = join(repoRoot, 'contracts', 'api', 'openapi.yaml')

/**
 * 这些不是 `/api/v1` 端点，扫描器会误认出来：
 * - 应用内路由（`/app/...`、`/login`）在少数 api 模块里被用来拼跳转链接；
 * - 打包进产物的静态资源。
 */
const nonEndpointPrefixes = [
  '/app',
  '/login',
  '/accept-invitation',
  '/join',
  '/agent-test',
]
const nonEndpointExact = new Set([
  '/',
  '/api/v1', // API_BASE_URL 的默认值，不是端点。
  '/artifex-hammer-mark-transparent.png',
])

/**
 * 前端**故意**去打、但契约里不存在的端点。每一条都必须有明确的降级路径，
 * 否则就是漂移而不是前瞻。
 */
const knownAbsentEndpoints = new Map<string, string>()

function readSpecPaths(): string[] {
  const paths: string[] = []
  for (const line of readFileSync(specPath, 'utf8').split(/\r?\n/)) {
    const match = /^ {2}(\/\S*):\s*$/.exec(line)
    if (match?.[1]) paths.push(match[1])
  }
  return paths
}

function collectSourceFiles(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) {
      collectSourceFiles(full, out)
    } else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) {
      out.push(full)
    }
  }
  return out
}

/** 同一文件里 `const NAME = '/x'` 与返回模板串的路径拼接函数。 */
function collectDefinitions(source: string): Map<string, string> {
  const definitions = new Map<string, string>()

  for (const match of source.matchAll(
    /const\s+([A-Za-z_$][\w$]*)\s*=\s*'(\/[^']*)'/g,
  )) {
    if (match[1] && match[2]) definitions.set(match[1], match[2])
  }
  // `const p = (a) => `/x/${a}`` 与 `function p(a) { return `/x/${a}` }`
  for (const match of source.matchAll(
    /(?:const\s+([A-Za-z_$][\w$]*)\s*=\s*\([^)]*\)(?::\s*string)?\s*=>\s*|function\s+([A-Za-z_$][\w$]*)\s*\([^)]*\)(?::\s*string)?\s*\{\s*return\s+)`([^`]*)`/g,
  )) {
    const name = match[1] ?? match[2]
    if (name && match[3]) definitions.set(name, match[3])
  }

  return definitions
}

/** 把 `${expr}` 展开：认识的路径常量/函数就代入，其余一律折叠成 `{p}`。 */
function expand(template: string, definitions: Map<string, string>, depth = 0): string {
  if (depth > 4) return template
  return template.replace(/\$\{([^}]*)\}/g, (_whole, expression: string) => {
    const name = /^\s*([A-Za-z_$][\w$]*)\s*(\(|$)/.exec(expression)?.[1]
    const definition = name ? definitions.get(name) : undefined
    return definition ? expand(definition, definitions, depth + 1) : '{p}'
  })
}

/**
 * 砍掉路径后面的查询串。
 *
 * 三种写法都要处理：`?a=b` 字面量；未能展开的嵌套模板（`…/revisions${query …`，
 * 因为内层反引号把外层模板截断了）；以及**没有跟在 `/` 后面**的 `{p}`——那是
 * `…/confirm${query}` 这类拼在段尾的查询串，不是一个路径段。
 */
function stripQuery(path: string): string {
  const cuts = [path.indexOf('?'), path.indexOf('${')]
  for (let index = 1; index < path.length; index += 1) {
    if (path.startsWith('{p}', index) && path[index - 1] !== '/') {
      cuts.push(index)
      break
    }
  }
  const cut = cuts.filter((index) => index >= 0).sort((a, b) => a - b)[0]
  return cut === undefined ? path : path.slice(0, cut)
}

function normalise(path: string): string {
  const trimmed = stripQuery(path).replace(/\/+$/, '')
  return trimmed === '' ? '/' : trimmed
}

function isEndpointCandidate(path: string): boolean {
  if (!path.startsWith('/')) return false
  if (nonEndpointExact.has(path)) return false
  /*
   * 全是占位段的路径不携带任何信息，必须丢掉。
   * `api/client.ts` 自己的归一化语句 `` `/${path}` `` 会展开成 `/{p}`，而 `{p}` 在
   * matchesSpec 里匹配一切——留着它，契约里每一条单段路径都会被判成「前端已接」，
   * 反向门禁直接失效。
   */
  const segments = path.split('/').filter(Boolean)
  if (segments.length === 0) return false
  if (segments.every((segment) => segment.startsWith('{') && segment.endsWith('}'))) {
    return false
  }
  return !nonEndpointPrefixes.some(
    (prefix) => path === prefix || path.startsWith(`${prefix}/`),
  )
}

type RequestPath = { path: string; file: string }

const allSourceFiles = collectSourceFiles(join(frontendRoot, 'src'))

function importsApiClient(source: string): boolean {
  return /from\s+'[^']*api\/client(\.ts)?'/.test(source)
}

/**
 * 路径拼接常常住在**不**自己 import `api/client` 的兄弟模块里
 * （`graphs/graphRequests.ts`、`audit/auditQuery.ts` 就是），只扫发请求的模块会漏掉它们。
 * 这里把发请求模块的相对 import 也拉进来，多一跳即可覆盖现有写法。
 */
function collectHelperModules(): Set<string> {
  const helpers = new Set<string>()

  for (const file of allSourceFiles) {
    const source = readFileSync(file, 'utf8')
    if (!importsApiClient(source)) continue

    for (const match of source.matchAll(/from\s+'(\.[^']*)'/g)) {
      const specifier = match[1]
      if (specifier === undefined) continue
      const base = join(file, '..', specifier.replace(/\.tsx?$/, ''))
      for (const candidate of [`${base}.ts`, `${base}.tsx`]) {
        if (!allSourceFiles.includes(candidate)) continue
        /*
         * 导航模块拼的是**应用内路由**，不是 API 路径。放进来会造成假的「已接」
         * 判定：`workspaceLocation.ts` 里那些 `/app/.../learning-paths/...` 片段
         * 会让反向门禁以为 `/learning-paths` 已经接上了。
         */
        if (candidate.split(/[\\/]/).includes('navigation')) continue
        helpers.add(candidate)
      }
    }
  }

  return helpers
}

const helperModules = collectHelperModules()

/**
 * `scope: 'strict'` 只看发请求的模块——正向门禁要的是精确：把 `extractionDiff.ts`
 * 里 `/title`、`/weight` 这类 JSON Pointer 当成端点会造出一堆假报警。
 *
 * `scope: 'wide'` 再加上一跳的辅助模块——反向门禁要的是召回：漏掉一个拼接函数就会
 * 把已经接好的接口写成「刻意不接」，那比多认几条无害的字符串糟糕得多
 *（多认的那些匹配不上任何契约路径，对判定没有影响）。
 */
function collectRequestPaths(scope: 'strict' | 'wide' = 'strict'): RequestPath[] {
  const found: RequestPath[] = []

  for (const file of allSourceFiles) {
    const source = readFileSync(file, 'utf8')
    const included = importsApiClient(source)
      || (scope === 'wide' && helperModules.has(file))
    if (!included) continue

    const definitions = collectDefinitions(source)
    const relativeFile = relative(repoRoot, file).split('\\').join('/')

    for (const match of source.matchAll(/(?:'(\/[^']*)'|`([^`]*)`)/g)) {
      const raw = match[1] ?? match[2]
      if (raw === undefined) continue
      const expanded = expand(raw, definitions)
      if (!expanded.startsWith('/')) continue
      const path = normalise(expanded)
      if (!isEndpointCandidate(path)) continue
      found.push({ path, file: relativeFile })
    }
  }

  return found
}

function matchesSpec(requestPath: string, specPath: string): boolean {
  const request = requestPath.split('/')
  const spec = specPath.split('/')
  if (request.length !== spec.length) return false

  return request.every((segment, index) => {
    const specSegment = spec[index] ?? ''
    if (specSegment.startsWith('{') && specSegment.endsWith('}')) return true
    if (segment.startsWith('{') && segment.endsWith('}')) return true
    return segment === specSegment
  })
}

describe('前端请求路径与 contracts/api/openapi.yaml', () => {
  const specPaths = readSpecPaths()
  const requestPaths = collectRequestPaths('strict')

  it('契约本身能被解析出成规模的路径表', () => {
    // 解析器一旦被 YAML 结构变化打瞎，下面那条断言会假绿；先证明它还看得见东西。
    assert.ok(
      specPaths.length > 100,
      `只从 ${specPath} 解析出 ${specPaths.length} 条路径，解析器可能已经失效`,
    )
  })

  it('扫描器确实认出了发请求的模块', () => {
    assert.ok(
      requestPaths.length > 100,
      `只扫出 ${requestPaths.length} 条请求路径，扫描器可能已经失效`,
    )
  })

  it('每一条前端请求路径都在正式契约里存在', () => {
    const allPaths = new Set(requestPaths.map((item) => item.path))
    /** 只作为前缀出现的路径常量（`const runsPath = '/agent/runs'`）本身不是端点。 */
    const isPrefixOnly = (path: string): boolean =>
      [...allPaths].some((other) => other !== path && other.startsWith(`${path}/`))

    const unmatched = new Map<string, Set<string>>()

    for (const { path, file } of requestPaths) {
      if (specPaths.some((specPath) => matchesSpec(path, specPath))) continue
      if (knownAbsentEndpoints.has(path)) continue
      if (isPrefixOnly(path)) continue
      const files = unmatched.get(path) ?? new Set<string>()
      files.add(file)
      unmatched.set(path, files)
    }

    const report = [...unmatched.entries()]
      .map(([path, files]) => `  ${path}  ←  ${[...files].join(', ')}`)
      .sort()
      .join('\n')

    assert.equal(
      unmatched.size,
      0,
      `以下路径不在 contracts/api/openapi.yaml 中：\n${report}\n` +
        '要么契约漏了这条路由，要么前端打了一条不存在的路径。'
        + '若这是带明确降级路径的前瞻探测，加进 knownAbsentEndpoints 并写清降级方式。',
    )
  })

  it('知情豁免名单没有沉淀成过期条目', () => {
    // 后端补齐这些路由之后，名单条目会静默变成谎言；让它自己喊出来。
    const stale = [...knownAbsentEndpoints.keys()].filter((path) =>
      specPaths.some((specPath) => matchesSpec(path, specPath)),
    )

    assert.deepEqual(
      stale,
      [],
      `以下路径已经进入契约，请从 knownAbsentEndpoints 移除：${stale.join(', ')}`,
    )
  })
})
