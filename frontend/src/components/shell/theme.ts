/**
 * 主题偏好。`system` 不写 data-theme，交给 tokens.css 里的
 * prefers-color-scheme 分支；另外两个值写死 data-theme 覆盖系统。
 */
export type ThemePreference = 'system' | 'light' | 'dark'

/** 与 index.html 首帧脚本共用同一个键，改这里必须同步改那边。 */
export const themeStorageKey = 'artifex:theme'
/** 新用户默认进入深灰工作区，与登录页和产品介绍页的视觉基调保持一致。 */
export const defaultThemePreference: ThemePreference = 'dark'

const order: ThemePreference[] = ['system', 'light', 'dark']

const labels: Record<ThemePreference, string> = {
  system: '跟随系统',
  light: '亮色',
  dark: '暗色',
}

const listeners = new Set<() => void>()
let listeningForStorage = false
let currentThemePreference: ThemePreference = defaultThemePreference
let hasUnpersistedThemePreference = false

function notifyThemeListeners(): void {
  for (const listener of [...listeners]) listener()
}

function handleThemeStorage(event: StorageEvent): void {
  if (event.key !== null && event.key !== themeStorageKey) return
  currentThemePreference = isThemePreference(event.newValue)
    ? event.newValue
    : defaultThemePreference
  hasUnpersistedThemePreference = false
  applyThemePreference(currentThemePreference)
  notifyThemeListeners()
}

function startListeningForStorage(): void {
  if (
    listeningForStorage
    || typeof window === 'undefined'
    || typeof window.addEventListener !== 'function'
  ) return
  window.addEventListener('storage', handleThemeStorage)
  listeningForStorage = true
}

function stopListeningForStorage(): void {
  if (
    !listeningForStorage
    || typeof window === 'undefined'
    || typeof window.removeEventListener !== 'function'
  ) return
  window.removeEventListener('storage', handleThemeStorage)
  listeningForStorage = false
}

export function isThemePreference(value: unknown): value is ThemePreference {
  return value === 'system' || value === 'light' || value === 'dark'
}

export function getThemeLabel(preference: ThemePreference): string {
  return labels[preference]
}

/** 跟随系统 → 亮色 → 暗色 → 跟随系统。 */
export function nextThemePreference(
  preference: ThemePreference,
): ThemePreference {
  const index = order.indexOf(preference)
  return order[(index + 1) % order.length]
}

export function readStoredTheme(): ThemePreference {
  if (hasUnpersistedThemePreference) return currentThemePreference
  try {
    if (typeof window === 'undefined') return currentThemePreference
    const stored = window.localStorage.getItem(themeStorageKey)
    currentThemePreference = isThemePreference(stored)
      ? stored
      : defaultThemePreference
    return currentThemePreference
  } catch {
    // 读不到存储时仍保留本会话最后一次选择。
    return currentThemePreference
  }
}

export function writeStoredTheme(preference: ThemePreference): void {
  currentThemePreference = preference
  try {
    if (typeof window === 'undefined') {
      hasUnpersistedThemePreference = true
      return
    }
    // `system` 也必须显式保存，否则无法区分用户选择与首次访问。
    window.localStorage.setItem(themeStorageKey, preference)
    hasUnpersistedThemePreference = false
  } catch {
    // 存不下只影响下次打开时的记忆，本会话继续使用内存真值。
    hasUnpersistedThemePreference = true
  }
}

export function applyThemePreference(preference: ThemePreference): void {
  if (typeof document === 'undefined') return
  const root = document.documentElement
  if (preference === 'system') {
    delete root.dataset.theme
    return
  }
  root.dataset.theme = preference
}

/** The only application-level write path for the shared theme preference. */
export function setThemePreference(preference: ThemePreference): void {
  applyThemePreference(preference)
  writeStoredTheme(preference)
  notifyThemeListeners()
}

/** Subscribe React and non-React consumers to same-tab and cross-tab changes. */
export function subscribeThemePreference(listener: () => void): () => void {
  listeners.add(listener)
  if (listeners.size === 1) {
    applyThemePreference(readStoredTheme())
    startListeningForStorage()
  }
  return () => {
    listeners.delete(listener)
    if (listeners.size === 0) stopListeningForStorage()
  }
}
