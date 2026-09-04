import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  defaultThemePreference,
  getThemeLabel,
  isThemePreference,
  nextThemePreference,
  readStoredTheme,
  themeStorageKey,
  writeStoredTheme,
  type ThemePreference,
} from './theme.ts'

function withStorage(seed: Record<string, string> = {}): Map<string, string> {
  const values = new Map(Object.entries(seed))
  ;(globalThis as { window?: unknown }).window = {
    localStorage: {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => values.set(key, String(value)),
    },
  }
  return values
}

afterEach(() => {
  delete (globalThis as { window?: unknown }).window
})

describe('theme preference', () => {
  it('defaults new users to the dark gray workspace theme', () => {
    withStorage()
    assert.equal(readStoredTheme(), 'dark')
    assert.equal(defaultThemePreference, 'dark')
  })

  it('persists an explicit system preference instead of treating it as new user state', () => {
    const values = withStorage()
    writeStoredTheme('system')
    assert.equal(values.get(themeStorageKey), 'system')
    assert.equal(readStoredTheme(), 'system')
  })

  it('keeps the current-session preference when storage is not writable', () => {
    const values = new Map([[themeStorageKey, 'dark']])
    let writable = false
    ;(globalThis as { window?: unknown }).window = {
      localStorage: {
        getItem: (key: string) => values.get(key) ?? null,
        setItem: (key: string, value: string) => {
          if (!writable) throw new Error('storage blocked')
          values.set(key, String(value))
        },
      },
    }

    writeStoredTheme('light')
    assert.equal(readStoredTheme(), 'light')

    // 恢复模块级真值，避免污染后续用例。
    writable = true
    writeStoredTheme('dark')
  })

  it('cycles system → light → dark → system', () => {
    assert.equal(nextThemePreference('system'), 'light')
    assert.equal(nextThemePreference('light'), 'dark')
    assert.equal(nextThemePreference('dark'), 'system')
  })

  it('accepts only the three known values', () => {
    assert.equal(isThemePreference('system'), true)
    assert.equal(isThemePreference('light'), true)
    assert.equal(isThemePreference('dark'), true)
    assert.equal(isThemePreference('sepia'), false)
    assert.equal(isThemePreference(null), false)
  })

  it('labels every preference', () => {
    const preferences: ThemePreference[] = ['system', 'light', 'dark']
    for (const preference of preferences) {
      assert.ok(getThemeLabel(preference).length > 0, preference)
    }
  })

  /*
   * index.html 的首帧脚本按同一个键读取偏好，用来在 React 挂载前就写上
   * data-theme。键名一旦改动而那边没跟着改，暗色用户每次刷新都会闪一下白。
   */
  it('keeps the storage key the first-paint script reads', () => {
    assert.equal(themeStorageKey, 'artifex:theme')
  })
})
