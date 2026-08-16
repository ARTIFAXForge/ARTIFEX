/**
 * 主题偏好。`system` 不写 data-theme，交给 tokens.css 里的
 * prefers-color-scheme 分支；另外两个值写死 data-theme 覆盖系统。
 */
export type ThemePreference = 'system' | 'light' | 'dark'

/** 与 index.html 首帧脚本共用同一个键，改这里必须同步改那边。 */
export const themeStorageKey = 'artifex:theme'

const order: ThemePreference[] = ['system', 'light', 'dark']

const labels: Record<ThemePreference, string> = {
  system: '跟随系统',
  light: '亮色',
  dark: '暗色',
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
  try {
    const stored = window.localStorage.getItem(themeStorageKey)
    return isThemePreference(stored) ? stored : 'system'
  } catch {
    // 隐私模式下读不到存储；跟随系统是安全的退路。
    return 'system'
  }
}

export function writeStoredTheme(preference: ThemePreference): void {
  try {
    if (preference === 'system') {
      window.localStorage.removeItem(themeStorageKey)
      return
    }
    window.localStorage.setItem(themeStorageKey, preference)
  } catch {
    // 存不下只影响下次打开时的记忆，不影响本次切换。
  }
}

export function applyThemePreference(preference: ThemePreference): void {
  const root = document.documentElement
  if (preference === 'system') {
    delete root.dataset.theme
    return
  }
  root.dataset.theme = preference
}
