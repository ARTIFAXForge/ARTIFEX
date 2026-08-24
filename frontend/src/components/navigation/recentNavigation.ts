import type { WorkspaceSection } from './navigationConfig'

export type RecentNavigationEntry = {
  section: WorkspaceSection
  visitedAt: number
}

const recentNavigationStorageKey = 'artifex:recent-navigation:v2'
const legacyRecentNavigationStorageKey = 'artifex:recent-navigation:v1'
const recentNavigationHiddenStorageKey =
  'artifex:recent-navigation:hidden:v1'
const maximumRecentEntries = 12
const workspaceSections = new Set<WorkspaceSection>([
  'dashboard',
  'agent',
  'data-sources',
  'imports',
  'resumes',
  'matching',
  'jobs',
  'fields',
  'skills',
  'extraction-runs',
  'discovery-records',
  'graphs',
  'audit',
  'workspace-admin',
])

function isWorkspaceSection(value: unknown): value is WorkspaceSection {
  return (
    typeof value === 'string' &&
    workspaceSections.has(value as WorkspaceSection)
  )
}

function isRecentNavigationEntry(
  value: unknown,
): value is RecentNavigationEntry {
  if (!value || typeof value !== 'object') {
    return false
  }

  const candidate = value as Partial<RecentNavigationEntry>

  return (
    isWorkspaceSection(candidate.section) &&
    typeof candidate.visitedAt === 'number' &&
    Number.isFinite(candidate.visitedAt)
  )
}

function migrateLegacyEntries(): RecentNavigationEntry[] {
  const storedValue = window.localStorage.getItem(
    legacyRecentNavigationStorageKey,
  )

  if (!storedValue) {
    return []
  }

  const parsedValue: unknown = JSON.parse(storedValue)

  if (!Array.isArray(parsedValue)) {
    return []
  }

  const migratedAt = Date.now()

  return parsedValue
    .filter(isWorkspaceSection)
    .slice(0, maximumRecentEntries)
    .map((section, index) => ({
      section,
      visitedAt: migratedAt - index,
    }))
}

export function readRecentNavigationEntries(): RecentNavigationEntry[] {
  if (typeof window === 'undefined') {
    return []
  }

  try {
    const storedValue = window.localStorage.getItem(
      recentNavigationStorageKey,
    )

    if (!storedValue) {
      return migrateLegacyEntries()
    }

    const parsedValue: unknown = JSON.parse(storedValue)

    if (!Array.isArray(parsedValue)) {
      return []
    }

    return parsedValue
      .filter(isRecentNavigationEntry)
      .sort((left, right) => right.visitedAt - left.visitedAt)
      .slice(0, maximumRecentEntries)
  } catch {
    return []
  }
}

export function addRecentNavigationEntry(
  entries: RecentNavigationEntry[],
  section: WorkspaceSection,
  visitedAt = Date.now(),
): RecentNavigationEntry[] {
  return [
    { section, visitedAt },
    ...entries.filter((entry) => entry.section !== section),
  ].slice(0, maximumRecentEntries)
}

export function writeRecentNavigationEntries(
  entries: RecentNavigationEntry[],
): void {
  if (typeof window === 'undefined') {
    return
  }

  try {
    window.localStorage.setItem(
      recentNavigationStorageKey,
      JSON.stringify(entries.slice(0, maximumRecentEntries)),
    )
  } catch {
    // 本地存储不可用时保留当前会话内的 React 状态。
  }
}

export function clearRecentNavigationEntries(): void {
  if (typeof window === 'undefined') {
    return
  }

  try {
    window.localStorage.removeItem(recentNavigationStorageKey)
    window.localStorage.removeItem(legacyRecentNavigationStorageKey)
  } catch {
    // 本地存储不可用时仍允许清空当前会话内的 React 状态。
  }
}

export function readRecentNavigationHidden(): boolean {
  if (typeof window === 'undefined') {
    return false
  }

  try {
    return (
      window.localStorage.getItem(recentNavigationHiddenStorageKey) ===
      'true'
    )
  } catch {
    return false
  }
}

export function writeRecentNavigationHidden(isHidden: boolean): void {
  if (typeof window === 'undefined') {
    return
  }

  try {
    window.localStorage.setItem(
      recentNavigationHiddenStorageKey,
      String(isHidden),
    )
  } catch {
    // 隐私显示偏好仅作为本地便捷设置。
  }
}
