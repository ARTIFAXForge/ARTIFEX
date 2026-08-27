type ArtifactRecord = {
  recommendationId?: string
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
  artifactId: string,
): void {
  const store = readStore()
  const record = store[matchId] ?? {}
  record.recommendationId = artifactId
  store[matchId] = record
  writeStore(store)
}

export function getRememberedArtifact(matchId: string): string | null {
  const record = readStore()[matchId]
  if (!record) return null
  return record.recommendationId ?? null
}
