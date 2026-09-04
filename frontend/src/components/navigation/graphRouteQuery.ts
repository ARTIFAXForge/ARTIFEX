/**
 * 图谱工作台的查询串契约。
 *
 * 单独成一个模块而不是塞进 workspaceLocation.ts，是因为后者是全站路由的共用
 * 文件，改动面越小越好；这里只负责 `?view=&color=&pivot=…` 这一段的编解码。
 *
 * 三条硬规则：
 * 1. 所有参数都可选，缺省即页面默认值。**参数值不在白名单里不是 notFound**，
 *    而是当作没写——分享出去的链接不该因为对方版本旧了一个枚举值就整页 404。
 * 2. `pivot` / `sel` 只接受业务 ID（job_id / skill_id / field code）。Neo4j 的
 *    element_id 在每次 rebuild 后都会变，写进链接会让分享出去的地址静默指向一个
 *    不存在的节点——看起来是「打开了但什么都没选中」，没有任何报错。这里在
 *    解析与序列化两侧都把它挡掉。
 * 3. `expandedNodeIds` 不在这里，也不该进 URL：它天然由 element_id 构成且可能
 *    上百个，属于 sessionStorage。
 */

export type GraphViewMode = 'graph' | 'table'

export type GraphColorMode = 'kind' | 'tech' | 'level'

export const graphHopChoices = [1, 2, 3] as const

export type GraphHops = (typeof graphHopChoices)[number]

export type GraphViewQuery = {
  view?: GraphViewMode | undefined
  color?: GraphColorMode | undefined
  pivot?: string | undefined
  hops?: GraphHops | undefined
  sel?: string | undefined
  kinds?: string[] | undefined
  rels?: string[] | undefined
  cat?: string[] | undefined
  lvl?: string[] | undefined
  q?: string | undefined
  /** 领域透镜左栏的岗位关键词；同样由工作台路由统一持有。 */
  jobq?: string | undefined
}

/** 序列化顺序固定，保证 route → href → route 往返后字符串完全一致。 */
const listKeys = ['kinds', 'rels', 'cat', 'lvl'] as const

type GraphViewQueryListKey = (typeof listKeys)[number]

const viewChoices = new Set<string>(['graph', 'table'])
const colorChoices = new Set<string>(['kind', 'tech', 'level'])

/**
 * Neo4j element_id 的两种常见形状：
 *   `4:9f0f6f52-4a5c-4a5f-9b3e-2f0f6f52d3a1:1234`
 *   `9f0f6f52-4a5c-4a5f-9b3e-2f0f6f52d3a1:1234`
 * 业务 ID（field code、job_id、skill_id）都不长这样。
 */
const elementIdPattern =
  /^(?:\d+:)?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}:\d+$/i

export function looksLikeGraphElementId(value: string): boolean {
  return elementIdPattern.test(value.trim())
}

function readBusinessId(raw: string | null): string | undefined {
  const value = raw?.trim()
  if (!value) return undefined
  return looksLikeGraphElementId(value) ? undefined : value
}

function readList(raw: string | null): string[] | undefined {
  if (raw === null) return undefined
  const values: string[] = []
  for (const part of raw.split(',')) {
    const value = part.trim()
    if (value && !values.includes(value)) values.push(value)
  }
  // `kinds=` / `rels=` 表示用户明确取消了全部勾选；缺少参数才是默认全选。
  return values
}

export function parseGraphViewQuery(search: string): GraphViewQuery {
  const params = new URLSearchParams(search)
  const query: GraphViewQuery = {}

  const view = params.get('view')?.trim()
  if (view && viewChoices.has(view)) query.view = view as GraphViewMode

  const color = params.get('color')?.trim()
  if (color && colorChoices.has(color)) query.color = color as GraphColorMode

  const pivot = readBusinessId(params.get('pivot'))
  if (pivot) query.pivot = pivot

  const hops = Number(params.get('hops'))
  if ((graphHopChoices as readonly number[]).includes(hops)) {
    query.hops = hops as GraphHops
  }

  const sel = readBusinessId(params.get('sel'))
  if (sel) query.sel = sel

  for (const key of listKeys) {
    const values = readList(params.get(key))
    if (values !== undefined) query[key] = values
  }

  const keyword = params.get('q')?.trim()
  if (keyword) query.q = keyword

  const jobKeyword = params.get('jobq')?.trim()
  if (jobKeyword) query.jobq = jobKeyword

  return query
}

/** 返回不带 `?` 的查询串；全部缺省时返回空串（链接里就不会多出一个裸问号）。 */
export function serializeGraphViewQuery(query: GraphViewQuery): string {
  const params = new URLSearchParams()

  if (query.view) params.set('view', query.view)
  if (query.color) params.set('color', query.color)
  if (query.pivot && !looksLikeGraphElementId(query.pivot)) {
    params.set('pivot', query.pivot.trim())
  }
  if (query.hops !== undefined) params.set('hops', String(query.hops))
  if (query.sel && !looksLikeGraphElementId(query.sel)) {
    params.set('sel', query.sel.trim())
  }
  for (const key of listKeys) {
    if (query[key] !== undefined) {
      params.set(key, normalizeList(query[key]).join(','))
    }
  }
  if (query.q?.trim()) params.set('q', query.q.trim())
  if (query.jobq?.trim()) params.set('jobq', query.jobq.trim())

  return params.toString()
}

function normalizeList(values: string[]): string[] {
  const normalized: string[] = []
  for (const raw of values) {
    const value = raw.trim()
    if (value && !normalized.includes(value)) normalized.push(value)
  }
  return normalized
}

export function isGraphViewQueryEmpty(
  query: GraphViewQuery | undefined,
): boolean {
  return !query || serializeGraphViewQuery(query) === ''
}

/**
 * 只保留有值的键。GraphWorkbench 每次改一格筛选都会用它重建 query，
 * 空数组/空串留在对象里会让 `deepEqual` 对账失败，进而反复 replaceState。
 */
export function withGraphViewQuery(
  query: GraphViewQuery,
  patch: GraphViewQuery,
): GraphViewQuery {
  return parseGraphViewQuery(
    serializeGraphViewQuery({ ...query, ...patch }),
  )
}

export type { GraphViewQueryListKey }
