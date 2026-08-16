import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  getThemeLabel,
  isThemePreference,
  nextThemePreference,
  themeStorageKey,
  type ThemePreference,
} from './theme.ts'

describe('theme preference', () => {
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
