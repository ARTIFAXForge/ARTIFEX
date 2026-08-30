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
const knownAbsentEndpoints = new Map<string, string>([
  [
    '/jobs/{p}/evidence-quality',
    'JD 质量页先探这条服务端审计接口，404 时回退到 getJob + 抽取 + 图谱自行拼装'
      + '「降级视图」（见 features/evidence-quality/api.ts 的 getJobEvidenceQuality）。'
      + '后端补上这条路由后，把这一项从名单里删掉。',
  ],
])

function decided(paths: string[], reason: string): [string, string][] {
  return paths.map((path) => [path, reason])
}

/**
 * 契约里存在、前端**刻意不接**的路径，以及不接的原因。
 *
 * 这份清单是给下一个人看的：不写理由，下次审计又要把这几十条重新判断一遍。
 * 后端新增路由时，要么接上，要么在这里签个字。接上之后要把条目删掉——
 * 「未接清单没有沉淀成过期条目」那条测试会盯着。
 */
const unwiredEndpoints = new Map<string, string>([
  ...decided(
    [
      '/dev/evidence/{workspace_id}/{evidence_id}',
      '/dev/graphrag/{workspace_id}/graph',
      '/dev/graphrag/{workspace_id}/entities/{entity_id}',
      '/dev/graphrag/{workspace_id}/entities/{entity_id}/provenance',
      '/dev/graphrag/{workspace_id}/relationships/{relationship_id}',
      '/dev/graphrag/{workspace_id}/relationships/{relationship_id}/provenance',
      '/dev/graphrag/{workspace_id}/query',
      '/internal/evidence/debug/search',
    ],
    '开发态 / 内部调试路由。它们按 workspace_id 走路径参数而不是 X-Workspace-ID 头，'
      + '本来就不面向工作区用户；产品界面接上去等于把调试面板当功能卖。',
  ),
  ...decided(
    ['/evidence/search', '/evidence/{evidence_id}'],
    '全局证据检索。产品里的证据一律从各自宿主就地下钻（JD 质量页、图谱节点、匹配报告），'
      + '不存在「先搜证据再找岗位」的用户路径；开这个入口等于再造一个搜索产品。',
  ),
  ...decided(
    ['/agent/operations/observation', '/agent/operations/rollout'],
    '面向运维的观测与放量开关，不是工作区用户的功能。'
      + '正式页只接 /agent/operations/readiness，因为「Worker 起没起来」会直接影响用户能否发起 Run。',
  ),
  ...decided(
    [
      '/jobs/{job_id}/evolution/analyze',
      '/jobs/{job_id}/evolution/latest',
      '/jobs/{job_id}/evolution/{evolution_id}/approve',
      '/jobs/{job_id}/evolution/supplements/{supplement_run_id}',
    ],
    '岗位能力演化的分析与逐项裁决。唯一接过它们的是 Agent 页那块常驻工件面板，'
      + '而 Agent 页已经改成纯对话——把「跑一次分析、勾选候选项、写回图谱」这种多步'
      + '裁决塞进对话流，操作者会在滚动里丢掉自己勾了什么。这套界面要回来，得挂在'
      + '岗位详情页（那里本来就有版本与能力项的上下文），不是挂回对话里。',
  ),
  ...decided(
    ['/dashboard/role-growth-by-source', '/dashboard/posting-trend'],
    '按来源拆开的份额透视表与发帖时间轴。它们唯一的消费者是已下线的「岗位动态」页；'
      + '其余界面读的是 /dashboard/role-growth（跨来源 canonical 去重）与 '
      + '/dashboard/dynamics（采集口径），三者去重基准互不相同，不能互相替代。'
      + '要重新接上，得先有一个页面负责把 dedupe_basis 的差异讲清楚。',
  ),
  ...decided(
    ['/auth/sso/{provider}/callback'],
    '浏览器重定向目标：provider 回跳到这条后端路由，后端建立会话再 302 回前端。'
      + '前端从不 fetch 它，接了反而会破坏 state/nonce 校验。',
  ),
  ...decided(
    [
      '/job-source-bindings/{binding_id}/locators',
      '/job-source-bindings/{binding_id}/resolve-locator',
    ],
    '采集管道内部的多级 Locator 排查接口。数据源页面暴露的是「配置、跑一轮、看结果」，'
      + 'Locator 解析属于后端抓取实现细节，放进界面只会让运营以为自己该去调它。',
  ),
  ...decided(
    ['/resumes/{resume_id}/progress'],
    '单份简历的解析进度。解析工作台读 /resume-workbench/queue 的聚合队列，'
      + '一次拿到全部在解析中的条目及其进度，逐份轮询是重复能力且会放大请求数。',
  ),
  ...decided(
    ['/resume-skills/{resume_skill_id}/archive', '/resume-skills/{resume_skill_id}/unarchive'],
    '单条简历技能的归档。当前产品在「简历」这一粒度做归档/恢复，'
      + '技能条目由解析结果与人工确认共同决定，没有单独归档的用户场景。',
  ),
  ...decided(
    [
      '/learning-paths',
      '/learning-paths/{learning_path_id}',
      '/learning-paths/{learning_path_id}/progress',
      '/learning-paths/{learning_path_id}/progress-events',
      '/matches/{match_id}/learning-path',
    ],
    '独立的学习路径资源与进度跟踪。赛题要求到「岗位学习路径规划」为止：生成走'
      + ' /resume-workbench/learning-paths，匹配报告的 report.path 已经带回可展示的三阶段，'
      + '刷新后也还在。学习进度打卡是运营功能，超出题面，本轮不做。',
  ),
])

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
  const widePaths = collectRequestPaths('wide').map((item) => item.path)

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

  it('契约里的每条路径都有明确归属', () => {
    /*
     * 反方向的门禁。上面那条防的是「前端打了契约里没有的路径」；这条防的是
     * 「后端加了路由，前端既没接也没人记录为什么不接」——那 40 多条未接接口此前
     * 没有任何记录，每次审计都要重新列一遍、重新判断一遍。
     *
     * 归属只有两种：扫描器能证明前端在打，或者在 unwiredEndpoints 里写明原因。
     */
    const undecided = specPaths.filter((specPath) => {
      if (widePaths.some((request) => matchesSpec(request, specPath))) return false
      return !unwiredEndpoints.has(specPath)
    })

    assert.deepEqual(
      undecided,
      [],
      '以下契约路径前端既没有调用，也没有在 unwiredEndpoints 里说明为什么不接：\n'
        + undecided.map((path) => `  ${path}`).join('\n')
        + '\n新增后端路由时必须做出决定并记录，不能让它悄悄躺成盲区。',
    )
  })

  it('未接清单没有沉淀成过期条目', () => {
    // 前端后来接上了某条，却忘了从清单里删掉——那条理由就变成了谎言。
    const stale = [...unwiredEndpoints.keys()].filter((specPath) =>
      widePaths.some((request) => matchesSpec(request, specPath)),
    )

    assert.deepEqual(
      stale,
      [],
      `以下路径前端已经接上，请从 unwiredEndpoints 移除：\n${stale.map((p) => `  ${p}`).join('\n')}`,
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
