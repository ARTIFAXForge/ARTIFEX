import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  RAIL_HIDDEN_QUERY,
  isRailHidden,
  subscribeToRailVisibility,
} from './railVisibility.ts'

type Listener = () => void

function installMatchMedia(matches: boolean): {
  listeners: Listener[]
  queries: string[]
} {
  const listeners: Listener[] = []
  const queries: string[] = []
  const globalWindow = globalThis as unknown as { window?: unknown }
  globalWindow.window = {
    matchMedia(query: string) {
      queries.push(query)
      return {
        matches,
        addEventListener(_type: string, listener: Listener) {
          listeners.push(listener)
        },
        removeEventListener(_type: string, listener: Listener) {
          const index = listeners.indexOf(listener)
          if (index >= 0) listeners.splice(index, 1)
        },
      }
    },
  }
  return { listeners, queries }
}

describe('railVisibility', () => {
  afterEach(() => {
    delete (globalThis as unknown as { window?: unknown }).window
  })

  it('reports the rail as hidden below the 960px breakpoint', () => {
    const { queries } = installMatchMedia(true)
    assert.equal(isRailHidden(), true)
    assert.deepEqual(queries, [RAIL_HIDDEN_QUERY])
  })

  it('reports the rail as visible at desktop width', () => {
    installMatchMedia(false)
    assert.equal(isRailHidden(), false)
  })

  // 服务端渲染与不支持 matchMedia 的环境下必须退回桌面布局：顶栏那个菜单在
  // 桌面宽度是 display:none，误判成「侧栏已隐藏」会让回调交给看不见的组件。
  it('falls back to the desktop layout without matchMedia', () => {
    assert.equal(isRailHidden(), false)
    assert.equal(typeof subscribeToRailVisibility(() => undefined), 'function')
  })

  it('subscribes and unsubscribes on the shared query', () => {
    const { listeners } = installMatchMedia(true)
    const unsubscribe = subscribeToRailVisibility(() => undefined)
    assert.equal(listeners.length, 1)
    unsubscribe()
    assert.equal(listeners.length, 0)
  })
})
