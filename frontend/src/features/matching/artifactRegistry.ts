export type DerivedArtifactKind = 'recommendation' | 'learning-path'

type ArtifactEntry = {
  recommendationId?: string
  learningPathId?: string
}

const STORAGE_KEY = 'artifex.matching-artifacts.v1'
const MATCH_HISTORY_STORAGE_KEY = 'artifex.matching-history.v1'
const MATCH_HISTORY_LIMIT = 100
const memoryRegistry = new Map<string, ArtifactEntry>()
const memoryMatchIds: string[] = []

function readStoredRegistry(): Record<string, ArtifactEntry> {
  if (typeof window === 'undefined') return {}
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY)
    if (!stored) return {}
    const parsed = JSON.parse(stored) as unknown
    return typeof parsed === 'object' && parsed !== null
      ? parsed as Record<string, ArtifactEntry>
      : {}
  } catch {
    return {}
  }
}

function persistRegistry(registry: Record<string, ArtifactEntry>): void {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(registry))
  } catch {
    // Private browsing or a storage quota must not break the active workflow.
  }
}

function readStoredMatchIds(): string[] {
  if (typeof window === 'undefined') return []
  try {
    const stored = window.localStorage.getItem(MATCH_HISTORY_STORAGE_KEY)
    if (!stored) return []
    const parsed = JSON.parse(stored) as unknown
    if (!Array.isArray(parsed)) return []
    return parsed
      .filter((value): value is string => typeof value === 'string')
      .map((value) => value.trim())
      .filter(Boolean)
      .slice(0, MATCH_HISTORY_LIMIT)
  } catch {
    return []
  }
}

function persistMatchIds(matchIds: string[]): void {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.setItem(
      MATCH_HISTORY_STORAGE_KEY,
      JSON.stringify(matchIds.slice(0, MATCH_HISTORY_LIMIT)),
    )
  } catch {
    // The exact-ID fallback remains available in memory for this page session.
  }
}

export function rememberMatchId(matchId: string): void {
  const normalizedMatchId = matchId?.trim() ?? ''
  if (!normalizedMatchId) return

  const nextIds = [
    normalizedMatchId,
    ...memoryMatchIds,
    ...readStoredMatchIds(),
  ].filter((value, index, values) => values.indexOf(value) === index)
    .slice(0, MATCH_HISTORY_LIMIT)

  memoryMatchIds.splice(0, memoryMatchIds.length, ...nextIds)
  persistMatchIds(nextIds)
}

export function getRememberedMatchIds(): string[] {
  return [...memoryMatchIds, ...readStoredMatchIds()]
    .filter((value, index, values) => values.indexOf(value) === index)
    .slice(0, MATCH_HISTORY_LIMIT)
}

export function rememberDerivedArtifact(
  matchId: string,
  kind: DerivedArtifactKind,
  artifactId: string | null | undefined,
): void {
  const normalizedMatchId = matchId?.trim() ?? ''
  const normalizedArtifactId = artifactId?.trim()
  if (!normalizedMatchId || !normalizedArtifactId) return

  const current = memoryRegistry.get(normalizedMatchId) ?? {}
  const next: ArtifactEntry = kind === 'recommendation'
    ? { ...current, recommendationId: normalizedArtifactId }
    : { ...current, learningPathId: normalizedArtifactId }
  memoryRegistry.set(normalizedMatchId, next)

  const stored = readStoredRegistry()
  stored[normalizedMatchId] = { ...stored[normalizedMatchId], ...next }
  persistRegistry(stored)
}

export function getRememberedArtifactId(
  matchId: string,
  kind: DerivedArtifactKind,
): string | null {
  const normalizedMatchId = matchId?.trim() ?? ''
  if (!normalizedMatchId) return null

  const memoryValue = memoryRegistry.get(normalizedMatchId)
  const storedValue = readStoredRegistry()[normalizedMatchId]
  const value = kind === 'recommendation'
    ? memoryValue?.recommendationId ?? storedValue?.recommendationId
    : memoryValue?.learningPathId ?? storedValue?.learningPathId
  return value?.trim() || null
}

export function clearDerivedArtifactRegistry(): void {
  memoryRegistry.clear()
  memoryMatchIds.splice(0, memoryMatchIds.length)
  if (typeof window === 'undefined') return
  try {
    window.localStorage.removeItem(STORAGE_KEY)
    window.localStorage.removeItem(MATCH_HISTORY_STORAGE_KEY)
  } catch {
    // Tests and non-persistent environments can continue with the memory map.
  }
}
