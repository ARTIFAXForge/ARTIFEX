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

// 键按工作区隔离：同一台机器切换工作区后不应把上一个工作区的岗位带过去。
const storageKey = parseSettingsStorageKey(null)

/** 最小 Storage 替身；failOnWrite 模拟隐私模式/配额已满时 setItem 抛错。 */
function memoryStorage(failOnWrite = false) {
  const entries = new Map<string, string>()
  return {
    get length(): number {
      return entries.size
    },
    key(index: number): string | null {
      return [...entries.keys()][index] ?? null
    },
    getItem(key: string): string | null {
      return entries.get(key) ?? null
    },
    setItem(key: string, value: string): void {
      if (failOnWrite) throw new Error('QuotaExceededError')
      entries.set(key, value)
    },
    removeItem(key: string): void {
      entries.delete(key)
    },
    clear(): void {
      entries.clear()
    },
  }
}

function useStorage(store: Storage | null): void {
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: store,
  })
}

/** 隐私模式下取 localStorage 这个属性本身就抛，不必等到 getItem。 */
function useThrowingStorage(): void {
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    get() {
      throw new Error('SecurityError: access is denied for this document')
    },
  })
}

afterEach(() => {
  Reflect.deleteProperty(globalThis, 'localStorage')
  setApiRequestContext({})
})

describe('parse settings persistence', () => {
  it('round-trips the settings the user actually chose', () => {
    useStorage(memoryStorage())

    writeParseSettings({
      target_job_id: 'job_7',
      target_job_name: '大模型算法工程师',
      normalize_skills: false,
      hallucination_guard: true,
      auto_confirm_threshold: 0.75,
    })

    assert.deepEqual(readParseSettings(), {
      target_job_id: 'job_7',
      target_job_name: '大模型算法工程师',
      normalize_skills: false,
      hallucination_guard: true,
      auto_confirm_threshold: 0.75,
    })

    clearParseSettings()
    assert.deepEqual(readParseSettings(), defaultParseSettings)
  })

  it('falls back to defaults when storage is unavailable', () => {
    useThrowingStorage()
    assert.deepEqual(readParseSettings(), defaultParseSettings)
    assert.doesNotThrow(() => {
      writeParseSettings(defaultParseSettings)
    })
    assert.doesNotThrow(() => {
      clearParseSettings()
    })

    useStorage(null)
    assert.deepEqual(readParseSettings(), defaultParseSettings)
  })

  it('never lets a write failure break the current parse', () => {
    useStorage(memoryStorage(true))
    assert.doesNotThrow(() => {
      writeParseSettings({ ...defaultParseSettings, auto_confirm_threshold: 0.5 })
    })
    assert.deepEqual(readParseSettings(), defaultParseSettings)
  })

  it('rejects stored values that no longer match the settings shape', () => {
    const store = memoryStorage()
    useStorage(store)

    store.setItem(storageKey, 'not json at all')
    assert.deepEqual(readParseSettings(), defaultParseSettings)

    store.setItem(storageKey, JSON.stringify(['unexpected', 'array']))
    assert.deepEqual(readParseSettings(), defaultParseSettings)

    store.setItem(
      storageKey,
      JSON.stringify({
        target_job_id: '   ',
        target_job_name: 42,
        normalize_skills: 'yes',
        hallucination_guard: false,
        auto_confirm_threshold: '0.4',
      }),
    )
    assert.deepEqual(readParseSettings(), {
      ...defaultParseSettings,
      hallucination_guard: false,
    })
  })

  it('keeps each workspace preference separate', () => {
    const store = memoryStorage()
    useStorage(store)

    setApiRequestContext({ workspaceId: 'ws_a' })
    writeParseSettings({
      ...defaultParseSettings,
      target_job_id: 'job_a',
      target_job_name: 'A 岗位',
    })

    setApiRequestContext({ workspaceId: 'ws_b' })
    // 另一个工作区读不到 ws_a 的岗位：那个 id 在这里根本不存在。
    assert.deepEqual(readParseSettings(), defaultParseSettings)

    setApiRequestContext({ workspaceId: 'ws_a' })
    assert.equal(readParseSettings().target_job_id, 'job_a')

    // 清除只影响当前工作区。
    setApiRequestContext({ workspaceId: 'ws_b' })
    writeParseSettings({ ...defaultParseSettings, target_job_id: 'job_b' })
    clearParseSettings()
    assert.deepEqual(readParseSettings(), defaultParseSettings)
    setApiRequestContext({ workspaceId: 'ws_a' })
    assert.equal(readParseSettings().target_job_id, 'job_a')
  })

  it('clamps a stored threshold back into 0–1', () => {
    const store = memoryStorage()
    useStorage(store)

    store.setItem(storageKey, JSON.stringify({ auto_confirm_threshold: 4.2 }))
    assert.equal(readParseSettings().auto_confirm_threshold, 1)

    store.setItem(storageKey, JSON.stringify({ auto_confirm_threshold: -3 }))
    assert.equal(readParseSettings().auto_confirm_threshold, 0)

    // NaN 经 JSON.stringify 变成 null，等价于「字段缺失」→ 回默认阈值。
    store.setItem(storageKey, JSON.stringify({ auto_confirm_threshold: null }))
    assert.equal(
      readParseSettings().auto_confirm_threshold,
      defaultParseSettings.auto_confirm_threshold,
    )
  })
})
