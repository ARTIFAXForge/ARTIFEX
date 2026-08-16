import '@testing-library/jest-dom/vitest'

import { cleanup } from '@testing-library/react'
import { afterEach } from 'vitest'

function createMemoryStorage(): Storage {
  const values = new Map<string, string>()

  return {
    get length() {
      return values.size
    },
    clear() {
      values.clear()
    },
    getItem(key: string) {
      return values.get(key) ?? null
    },
    key(index: number) {
      return Array.from(values.keys())[index] ?? null
    },
    removeItem(key: string) {
      values.delete(key)
    },
    setItem(key: string, value: string) {
      values.set(key, String(value))
    },
  }
}

function ensureStorage(name: 'localStorage' | 'sessionStorage') {
  if (typeof window === 'undefined') return

  let storage: Storage | undefined
  try {
    storage = window[name]
    storage.setItem('__artifex_storage_probe__', '1')
    storage.removeItem('__artifex_storage_probe__')
  } catch {
    storage = createMemoryStorage()
    Object.defineProperty(window, name, {
      configurable: true,
      value: storage,
    })
  }

  if (typeof globalThis !== 'undefined') {
    Object.defineProperty(globalThis, name, {
      configurable: true,
      value: storage,
    })
  }
}

// Node 26 can expose jsdom with an opaque origin, where the native storage
// getter is unavailable unless a --localstorage-file is supplied. Tests should
// retain browser-like storage semantics without requiring a machine-local file.
ensureStorage('localStorage')
ensureStorage('sessionStorage')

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
