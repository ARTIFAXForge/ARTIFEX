import type { ArtifactView } from './types.ts'

type ArtifactRecord = {
  recommendationId?: string
  learningPathId?: string
}

type ArtifactStore = Record<string, ArtifactRecord>

const storageKey = 'artifex.candidate-workflow-artifacts.v1'

function readStore(): ArtifactStore {
  try {
    const value = window.localStorage.getItem(storageKey)
    if (!value) return {}
    const parsed = JSON.parse(value) as unknown
    return parsed && typeof parsed === 'object' ? parsed as ArtifactStore : {}
  } catch {
    return {}
  }
}

function writeStore(store: ArtifactStore): void {
  try {
    window.localStorage.setItem(storageKey, JSON.stringify(store))
  } catch {
    // Local storage is only a convenience for recovering exact artifact IDs.
  }
}

export function rememberArtifact(
  matchId: string,
  view: ArtifactView,
  artifactId: string,
): void {
  const store = readStore()
  const record = store[matchId] ?? {}
  if (view === 'recommendations') record.recommendationId = artifactId
  else record.learningPathId = artifactId
  store[matchId] = record
  writeStore(store)
}

export function getRememberedArtifact(
  matchId: string,
  view: ArtifactView,
): string | null {
  const record = readStore()[matchId]
  if (!record) return null
  return view === 'recommendations'
    ? record.recommendationId ?? null
    : record.learningPathId ?? null
}
