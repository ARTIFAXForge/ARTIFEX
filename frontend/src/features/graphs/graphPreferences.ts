/**
 * 图谱工作台的会话态。
 *
 * 状态分三层，这里只管中间那层：
 * - **URL 态**（切片、透镜、view/color/pivot/hops/sel/筛选）—— 事实源是地址栏，
 *   见 `components/navigation/graphRouteQuery.ts`。任何进了 URL 的东西才可分享。
 * - **会话态**（本文件）—— 面板宽度、Inspector 是否 pin、图例是否展开、最近快照。
 *   这些是「这台设备上这个人的习惯」，进 URL 只会污染分享出去的链接。
 * - **瞬时态**（viewport / hover / drag）—— 已经在画布内核的 ref + rAF 里，
 *   不要拉回 React。
 *
 * `expandedNodeIds` 特意放 sessionStorage 而不是 URL：它天然由 Neo4j 的
 * element_id 构成、可能上百个，而 element_id 在 rebuild 后会变。
 */

export type GraphPreferences = {
  /** ContextRail 宽度，最终写进 CSS 变量 `--graphs-rail-width`。 */
  railWidth: number
  legendExpanded: boolean
  /** 最近打开过的快照，最新的在前。 */
  recentSnapshots: string[]
}

export const graphRailMinWidth = 280
export const graphRailMaxWidth = 420
export const graphRailDefaultWidth = 320
const recentSnapshotLimit = 8

export const graphPreferencesDefaults: GraphPreferences = {
  railWidth: graphRailDefaultWidth,
  legendExpanded: true,
  recentSnapshots: [],
}

/**
 * 最近快照的旧键。GraphsPage 从第一版起就在写它，换键会让所有人的「上次看的
 * 快照」一次性丢失，所以新结构继续读写同一个键。
 */
const recentSnapshotStoragePrefix = 'artifex.graphs.recent-snapshot'
const preferencesStoragePrefix = 'artifex.graphs.preferences'
const expandedNodesStoragePrefix = 'artifex.graphs.expanded'

export function getRecentSnapshotStorageKey(workspaceId: string): string {
  return `${recentSnapshotStoragePrefix}:${workspaceId}`
}

function getPreferencesStorageKey(workspaceId: string): string {
  return `${preferencesStoragePrefix}:${workspaceId}`
}

function readStorage(storage: Storage | null, key: string): string {
  try {
    return storage?.getItem(key)?.trim() ?? ''
  } catch {
    return ''
  }
}

function writeStorage(storage: Storage | null, key: string, value: string): void {
  try {
    storage?.setItem(key, value)
  } catch {
    // 隐私模式 / 配额用尽下写不进去。会话态丢失不影响任何可分享的事实。
  }
}

function getLocalStorage(): Storage | null {
  try {
    return window.localStorage
  } catch {
    return null
  }
}

function getSessionStorage(): Storage | null {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

export function readRecentSnapshotId(workspaceId: string): string {
  return readStorage(getLocalStorage(), getRecentSnapshotStorageKey(workspaceId))
}

export function clampRailWidth(width: number): number {
  if (!Number.isFinite(width)) return graphRailDefaultWidth
  return Math.min(graphRailMaxWidth, Math.max(graphRailMinWidth, Math.round(width)))
}

/** 只接受结构正确的字段，其余回落到默认值——旧版本写进去的形状不该让整页崩掉。 */
export function normalizeGraphPreferences(value: unknown): GraphPreferences {
  if (typeof value !== 'object' || value === null) return graphPreferencesDefaults
  const raw = value as Partial<Record<keyof GraphPreferences, unknown>>
  const recentSnapshots: string[] = []

  if (Array.isArray(raw.recentSnapshots)) {
    for (const entry of raw.recentSnapshots) {
      if (typeof entry !== 'string') continue
      const snapshotId = entry.trim()
      if (snapshotId && !recentSnapshots.includes(snapshotId)) {
        recentSnapshots.push(snapshotId)
      }
      if (recentSnapshots.length >= recentSnapshotLimit) break
    }
  }

  return {
    railWidth: typeof raw.railWidth === 'number'
      ? clampRailWidth(raw.railWidth)
      : graphRailDefaultWidth,
    legendExpanded: typeof raw.legendExpanded === 'boolean'
      ? raw.legendExpanded
      : graphPreferencesDefaults.legendExpanded,
    recentSnapshots,
  }
}

export function readGraphPreferences(workspaceId: string): GraphPreferences {
  const raw = readStorage(getLocalStorage(), getPreferencesStorageKey(workspaceId))
  if (!raw) {
    const recent = readRecentSnapshotId(workspaceId)
    return recent
      ? { ...graphPreferencesDefaults, recentSnapshots: [recent] }
      : graphPreferencesDefaults
  }

  try {
    return normalizeGraphPreferences(JSON.parse(raw))
  } catch {
    return graphPreferencesDefaults
  }
}

export function writeGraphPreferences(
  workspaceId: string,
  preferences: GraphPreferences,
): void {
  writeStorage(
    getLocalStorage(),
    getPreferencesStorageKey(workspaceId),
    JSON.stringify(preferences),
  )
}

export function addRecentSnapshot(
  preferences: GraphPreferences,
  snapshotId: string,
): GraphPreferences {
  const id = snapshotId.trim()
  if (!id) return preferences
  if (preferences.recentSnapshots[0] === id) return preferences

  return {
    ...preferences,
    recentSnapshots: [
      id,
      ...preferences.recentSnapshots.filter((entry) => entry !== id),
    ].slice(0, recentSnapshotLimit),
  }
}

/**
 * 快照被删掉之后必须从「最近查看」里消失。
 *
 * 留着它有两个后果：目录页会给一个点下去必然 404 的排序提示，而旧键
 * （`upgradeLegacyGraphRoute` 还在读它）会把一条老链接升级成一个已经不存在的
 * 快照层级——用户看到的是「快照不存在」，却完全不知道自己什么时候选过它。
 */
export function forgetRecentSnapshot(
  preferences: GraphPreferences,
  snapshotId: string,
): GraphPreferences {
  const id = snapshotId.trim()
  if (!id) return preferences
  if (!preferences.recentSnapshots.includes(id)) return preferences

  return {
    ...preferences,
    recentSnapshots: preferences.recentSnapshots.filter((entry) => entry !== id),
  }
}

/** 同时清掉旧键：两条读取路径必须对同一个事实收敛。 */
export function forgetRecentSnapshotId(
  workspaceId: string,
  snapshotId: string,
): void {
  const id = snapshotId.trim()
  if (!id) return

  const storage = getLocalStorage()
  const legacyKey = getRecentSnapshotStorageKey(workspaceId)
  if (readStorage(storage, legacyKey) === id) {
    try {
      storage?.removeItem(legacyKey)
    } catch {
      // 同 writeStorage：写不进去不影响任何可分享的事实。
    }
  }

  writeGraphPreferences(
    workspaceId,
    forgetRecentSnapshot(readGraphPreferences(workspaceId), id),
  )
}

/** 兼容旧键，让「上次看的快照」在新旧两条读取路径上是同一个事实。 */
export function rememberRecentSnapshotId(
  workspaceId: string,
  snapshotId: string,
): void {
  const id = snapshotId.trim()
  if (!id) return
  writeStorage(getLocalStorage(), getRecentSnapshotStorageKey(workspaceId), id)
  writeGraphPreferences(
    workspaceId,
    addRecentSnapshot(readGraphPreferences(workspaceId), id),
  )
}

function getExpandedNodesKey(workspaceId: string, sliceKey: string): string {
  return `${expandedNodesStoragePrefix}:${workspaceId}:${sliceKey}`
}

export function readExpandedNodeIds(
  workspaceId: string,
  sliceKey: string,
): string[] {
  const raw = readStorage(
    getSessionStorage(),
    getExpandedNodesKey(workspaceId, sliceKey),
  )
  if (!raw) return []

  try {
    const parsed: unknown = JSON.parse(raw)
    return Array.isArray(parsed)
      ? parsed.filter((entry): entry is string => typeof entry === 'string')
      : []
  } catch {
    return []
  }
}

export function writeExpandedNodeIds(
  workspaceId: string,
  sliceKey: string,
  nodeIds: string[],
): void {
  writeStorage(
    getSessionStorage(),
    getExpandedNodesKey(workspaceId, sliceKey),
    JSON.stringify(nodeIds),
  )
}
