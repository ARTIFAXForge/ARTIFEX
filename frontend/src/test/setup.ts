import '@testing-library/jest-dom/vitest'

import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

// Recent Node releases expose an unavailable localStorage getter unless a file was
// configured. Keep each jsdom worker isolated instead of sharing such a file.
//
// The stub also has to replace a *partial* implementation: on Node 25 the getter
// yields a bare object with no Storage methods at all, which is truthy and would
// otherwise slip past a presence-only check and fail at the first call.
if (
  typeof window !== 'undefined' &&
  typeof window.localStorage?.setItem !== 'function'
) {
  const values = new Map<string, string>()
  const storage: Storage = {
    get length() {
      return values.size
    },
    clear() {
      values.clear()
    },
    getItem(key) {
      return values.get(key) ?? null
    },
    key(index) {
      return Array.from(values.keys())[index] ?? null
    },
    removeItem(key) {
      values.delete(key)
    },
    setItem(key, value) {
      values.set(key, String(value))
    },
  }
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: storage,
  })
}

// jsdom ships no matchMedia; components that branch on the compact breakpoint
// need it to exist. Defaults to the desktop layout.
if (typeof window !== 'undefined' && !window.matchMedia) {
  window.matchMedia = (query: string): MediaQueryList => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  })
}

afterEach(() => {
  cleanup()
})
