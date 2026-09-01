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
    return isThemePreference(stored) ? stored : defaultThemePreference
  } catch {
    // 隐私模式下读不到存储；仍使用产品默认的深灰主题。
    return defaultThemePreference
  }
}

export function writeStoredTheme(preference: ThemePreference): void {
  try {
    // `system` 也必须显式保存，否则无法区分用户选择与首次访问。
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
