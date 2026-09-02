import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  addRecentNavigationEntry,
  clearAllRecentNavigationEntries,
  clearRecentNavigationEntries,
  isRecentNavigationEntry,
  readRecentNavigationEntries,
  readRecentNavigationHidden,
  writeRecentNavigationEntries,
  writeRecentNavigationHidden,
} from './recentNavigation.ts'

const recentKey = 'artifex:recent-navigation:v2'
const legacyKey = 'artifex:recent-navigation:v1'
const hiddenKey = 'artifex:recent-navigation:hidden:v1'

class MemoryStorage {
  readonly values = new Map<string, string>()
  throwOnRead = false
  throwOnWrite = false

  getItem(key: string): string | null {
    if (this.throwOnRead) throw new Error('storage read blocked')
    return this.values.get(key) ?? null
  }

  setItem(key: string, value: string): void {
    if (this.throwOnWrite) throw new Error('storage write blocked')
    this.values.set(key, value)
  }

  removeItem(key: string): void {
    if (this.throwOnWrite) throw new Error('storage write blocked')
    this.values.delete(key)
  }
}

function installWindow(storage: MemoryStorage): void {
  Object.defineProperty(globalThis, 'window', {
    configurable: true,
    value: { localStorage: storage },
  })
}

afterEach(() => {
  Reflect.deleteProperty(globalThis, 'window')
})

describe('recent navigation persistence', () => {
  it('validates entries without accepting malformed or non-finite data', () => {
    assert.equal(isRecentNavigationEntry(null), false)
    assert.equal(isRecentNavigationEntry('jobs'), false)
    assert.equal(isRecentNavigationEntry({ section: 'not-a-section', visitedAt: 1 }), false)
    assert.equal(isRecentNavigationEntry({ section: 'jobs', visitedAt: '1' }), false)
    assert.equal(isRecentNavigationEntry({ section: 'jobs', visitedAt: Number.NaN }), false)
    assert.equal(isRecentNavigationEntry({ section: 'jobs', visitedAt: 1 }), true)
  })

  it('returns safe defaults when browser storage is absent or unreadable', () => {
    assert.deepEqual(readRecentNavigationEntries(), [])
    assert.equal(readRecentNavigationHidden(), false)
    writeRecentNavigationEntries([{ section: 'jobs', visitedAt: 1 }])
    clearRecentNavigationEntries()
    writeRecentNavigationHidden(true)

    const storage = new MemoryStorage()
    installWindow(storage)
    storage.throwOnRead = true
    assert.deepEqual(readRecentNavigationEntries(), [])
    assert.equal(readRecentNavigationHidden(), false)
  })

  it('keeps entries per user and workspace scope and wipes every scope on logout', () => {
    const storage = new MemoryStorage()
    installWindow(storage)

    writeRecentNavigationEntries([{ section: 'jobs', visitedAt: 1 }], 'user_a:ws_1')
    writeRecentNavigationEntries([{ section: 'skills', visitedAt: 2 }], 'user_b:ws_1')

    assert.deepEqual(readRecentNavigationEntries('user_a:ws_1'), [{ section: 'jobs', visitedAt: 1 }])
    assert.deepEqual(readRecentNavigationEntries('user_b:ws_1'), [{ section: 'skills', visitedAt: 2 }])
    // 另一个账号/工作区看不到，未指定作用域的旧入口也看不到
    assert.deepEqual(readRecentNavigationEntries('user_a:ws_2'), [])
    assert.deepEqual(readRecentNavigationEntries(), [])

    clearRecentNavigationEntries('user_a:ws_1')
    assert.deepEqual(readRecentNavigationEntries('user_a:ws_1'), [])
    assert.deepEqual(readRecentNavigationEntries('user_b:ws_1'), [{ section: 'skills', visitedAt: 2 }])

    clearAllRecentNavigationEntries()
    assert.deepEqual(readRecentNavigationEntries('user_b:ws_1'), [])
    assert.equal(storage.values.size, 0)
  })

  it('migrates valid legacy sections and caps the stored history', () => {
    const storage = new MemoryStorage()
    installWindow(storage)
    storage.values.set(
      legacyKey,
      JSON.stringify([
        'jobs', 'invalid', 'skills', 'audit', 'graphs', 'matching',
        'agent', 'resumes', 'fields', 'imports', 'parse', 'talent',
        'evaluation', 'settings',
      ]),
    )

    const migrated = readRecentNavigationEntries()
    assert.equal(migrated.length, 12)
    assert.equal(migrated[0]?.section, 'jobs')
    assert.equal(migrated[1]?.section, 'skills')
    assert.ok((migrated[0]?.visitedAt ?? 0) > (migrated[1]?.visitedAt ?? 0))

    storage.values.set(legacyKey, JSON.stringify({ section: 'jobs' }))
    assert.deepEqual(readRecentNavigationEntries(), [])
  })

  it('filters, sorts and caps current entries, including malformed payloads', () => {
    const storage = new MemoryStorage()
    installWindow(storage)

    storage.values.set(recentKey, JSON.stringify({ section: 'jobs' }))
    assert.deepEqual(readRecentNavigationEntries(), [])

    const entries = Array.from({ length: 14 }, (_, index) => ({
      section: index % 2 === 0 ? 'jobs' : 'skills',
      visitedAt: index,
    }))
    storage.values.set(
      recentKey,
      JSON.stringify([...entries, { section: 'bad', visitedAt: 999 }]),
    )

    const read = readRecentNavigationEntries()
    assert.equal(read.length, 12)
    assert.equal(read[0]?.visitedAt, 13)
    assert.equal(read[11]?.visitedAt, 2)

    storage.values.set(recentKey, '{invalid json')
    assert.deepEqual(readRecentNavigationEntries(), [])
  })

  it('deduplicates additions and survives unavailable write storage', () => {
    const starting = Array.from({ length: 12 }, (_, index) => ({
      section: (index === 0 ? 'jobs' : 'skills') as 'jobs' | 'skills',
      visitedAt: index,
    }))
    const updated = addRecentNavigationEntry(starting, 'jobs', 100)
    assert.equal(updated.length, 12)
    assert.deepEqual(updated[0], { section: 'jobs', visitedAt: 100 })
    assert.equal(updated.filter((entry) => entry.section === 'jobs').length, 1)

    const storage = new MemoryStorage()
    installWindow(storage)
    writeRecentNavigationEntries(updated)
    assert.equal(JSON.parse(storage.values.get(recentKey) ?? '[]').length, 12)
    writeRecentNavigationHidden(true)
    assert.equal(readRecentNavigationHidden(), true)
    assert.equal(storage.values.get(hiddenKey), 'true')
    clearRecentNavigationEntries()
    assert.equal(storage.values.has(recentKey), false)
    assert.equal(storage.values.has(legacyKey), false)

    storage.throwOnWrite = true
    writeRecentNavigationEntries(updated)
    writeRecentNavigationHidden(false)
    clearRecentNavigationEntries()
  })
})
