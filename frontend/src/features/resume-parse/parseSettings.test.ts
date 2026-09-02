import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import { setApiRequestContext } from '../../api/client.ts'
import {
  clearParseSettings,
  defaultParseSettings,
  parseSettingsStorageKey,
  readParseSettings,
  writeParseSettings,
} from './parseSettings.ts'

function memoryStorage(failOnWrite = false): Storage {
  const entries = new Map<string, string>()
  return {
    get length() { return entries.size },
    key: (index) => [...entries.keys()][index] ?? null,
    getItem: (key) => entries.get(key) ?? null,
    setItem: (key, value) => {
      if (failOnWrite) throw new Error('QuotaExceededError')
      entries.set(key, value)
    },
    removeItem: (key) => { entries.delete(key) },
    clear: () => entries.clear(),
  }
}

function useStorage(storage: Storage | null): void {
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: storage,
  })
}

afterEach(() => {
  Reflect.deleteProperty(globalThis, 'localStorage')
  setApiRequestContext({})
})

describe('parse settings persistence', () => {
  it('persists only skill normalization and hallucination guard', () => {
    useStorage(memoryStorage())
    writeParseSettings({ normalize_skills: false, hallucination_guard: true })
    assert.deepEqual(readParseSettings(), {
      normalize_skills: false,
      hallucination_guard: true,
    })
    clearParseSettings()
    assert.deepEqual(readParseSettings(), defaultParseSettings)
  })

  it('ignores removed job and threshold fields from an old stored value', () => {
    const storage = memoryStorage()
    useStorage(storage)
    storage.setItem(parseSettingsStorageKey(null), JSON.stringify({
      target_job_id: 'job_legacy',
      auto_confirm_threshold: 0.7,
      normalize_skills: false,
      hallucination_guard: false,
    }))
    assert.deepEqual(readParseSettings(), {
      normalize_skills: false,
      hallucination_guard: false,
    })
  })

  it('isolates settings by workspace and tolerates storage failures', () => {
    const storage = memoryStorage()
    useStorage(storage)
    setApiRequestContext({ workspaceId: 'ws_a' })
    writeParseSettings({ normalize_skills: false, hallucination_guard: true })
    setApiRequestContext({ workspaceId: 'ws_b' })
    assert.deepEqual(readParseSettings(), defaultParseSettings)
    setApiRequestContext({ workspaceId: 'ws_a' })
    assert.equal(readParseSettings().normalize_skills, false)

    useStorage(memoryStorage(true))
    assert.doesNotThrow(() => writeParseSettings(defaultParseSettings))
    assert.deepEqual(readParseSettings(), defaultParseSettings)
  })
})
