import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  clampFontSize,
  defaultWorkbenchSettings,
  fontSizeMax,
  fontSizeMin,
  isReasoningEffort,
  readWorkbenchSettings,
  writeWorkbenchSettings,
} from './workbenchSettings.ts'

const storageKey = 'artifex:agent-workbench:settings'

/** 最小的 localStorage 替身：这些测试跑在 node 里，没有浏览器存储。 */
function withStorage(seed: Record<string, string> = {}): Map<string, string> {
  const values = new Map(Object.entries(seed))
  const storage = {
    get length() {
      return values.size
    },
    clear: () => values.clear(),
    getItem: (key: string) => values.get(key) ?? null,
    key: (index: number) => Array.from(values.keys())[index] ?? null,
    removeItem: (key: string) => {
      values.delete(key)
    },
    setItem: (key: string, value: string) => {
      values.set(key, String(value))
    },
  }
  ;(globalThis as { window?: unknown }).window = { localStorage: storage }
  return values
}

afterEach(() => {
  delete (globalThis as { window?: unknown }).window
})

describe('workbench settings', () => {
  it('clamps the font size into the supported range', () => {
    assert.equal(clampFontSize(9), fontSizeMin)
    assert.equal(clampFontSize(99), fontSizeMax)
    assert.equal(clampFontSize(14.6), 15)
    assert.equal(clampFontSize('14'), defaultWorkbenchSettings.fontSize)
  })

  it('accepts the empty effort as "let the server decide"', () => {
    assert.equal(isReasoningEffort(''), true)
    assert.equal(isReasoningEffort('high'), true)
    assert.equal(isReasoningEffort('turbo'), false)
  })

  it('round-trips a full settings object', () => {
    withStorage()
    writeWorkbenchSettings({
      fontSize: 16,
      defaultEffort: 'high',
      keepRunPill: false,
    })

    assert.deepEqual(readWorkbenchSettings(), {
      fontSize: 16,
      defaultEffort: 'high',
      keepRunPill: false,
    })
  })

  /*
   * 一个字段坏掉只回退**那一个**字段：用户改过的其他项没有理由跟着一起消失。
   */
  it('falls back per field rather than discarding the whole document', () => {
    withStorage({
      [storageKey]: JSON.stringify({
        fontSize: 'huge',
        defaultEffort: 'high',
        keepRunPill: 'yes',
      }),
    })

    assert.deepEqual(readWorkbenchSettings(), {
      fontSize: defaultWorkbenchSettings.fontSize,
      defaultEffort: 'high',
      keepRunPill: defaultWorkbenchSettings.keepRunPill,
    })
  })

  it('survives unparseable storage', () => {
    withStorage({ [storageKey]: '{not json' })

    assert.deepEqual(readWorkbenchSettings(), defaultWorkbenchSettings)
  })

  /*
   * 隐私模式下读写存储会抛。设置读不回来只该退回默认值，不该把这一页炸掉。
   */
  it('falls back to defaults when storage is unavailable at all', () => {
    assert.deepEqual(readWorkbenchSettings(), defaultWorkbenchSettings)
    assert.doesNotThrow(() =>
      writeWorkbenchSettings(defaultWorkbenchSettings),
    )
  })
})
