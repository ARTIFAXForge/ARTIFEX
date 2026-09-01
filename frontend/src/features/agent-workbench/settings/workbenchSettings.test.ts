import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  defaultWorkbenchSettings,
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
  it('round-trips a full settings object', () => {
    withStorage()
    writeWorkbenchSettings({
      keepRunPill: false,
      notifications: {
        desktop: true,
        webPush: true,
        email: true,
        sound: true,
        tabBadge: false,
        waitingInput: false,
        waitingApproval: true,
        completed: false,
        failed: true,
      },
      context: {
        historyEnabled: false,
        historyRetentionDays: 30,
      },
    })

    assert.deepEqual(readWorkbenchSettings(), {
      keepRunPill: false,
      notifications: {
        desktop: true,
        webPush: true,
        email: true,
        sound: true,
        tabBadge: false,
        waitingInput: false,
        waitingApproval: true,
        completed: false,
        failed: true,
      },
      context: {
        historyEnabled: false,
        historyRetentionDays: 30,
      },
    })
  })

  it('ignores removed and unknown settings fields', () => {
    withStorage({
      [storageKey]: JSON.stringify({
        // 旧版本的字号与推理偏好都不再属于本地工作台设置。
        fontSize: 16,
        // 旧版把推理档位存在浏览器里；现在必须忽略它，由 Session 配置唯一托管。
        defaultEffort: 'high',
        keepRunPill: false,
      }),
    })

    assert.deepEqual(readWorkbenchSettings(), {
      ...defaultWorkbenchSettings,
      keepRunPill: false,
    })
  })

  it('drops removed budget values and repairs notification fields', () => {
    withStorage({
      [storageKey]: JSON.stringify({
        keepRunPill: true,
        defaultBudget: {
          max_turns: 101,
          max_llm_requests: 20,
          max_tool_calls: -1,
          max_repeated_action: 4,
        },
        notifications: {
          desktop: 'yes',
          sound: true,
          completed: false,
        },
      }),
    })

    assert.deepEqual(readWorkbenchSettings(), {
      keepRunPill: true,
      notifications: {
        ...defaultWorkbenchSettings.notifications,
        sound: true,
        completed: false,
      },
      context: defaultWorkbenchSettings.context,
    })
  })

  it('falls back when the remaining field is invalid', () => {
    withStorage({
      [storageKey]: JSON.stringify({ keepRunPill: 'yes' }),
    })

    assert.deepEqual(readWorkbenchSettings(), defaultWorkbenchSettings)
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
