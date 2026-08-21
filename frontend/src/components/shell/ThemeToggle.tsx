import { useCallback, useEffect, useState } from 'react'
import { Monitor, Moon, Sun } from 'lucide-react'
import {
  applyThemePreference,
  getThemeLabel,
  nextThemePreference,
  readStoredTheme,
  writeStoredTheme,
  type ThemePreference,
} from './theme'

const icons: Record<ThemePreference, typeof Sun> = {
  system: Monitor,
  light: Sun,
  dark: Moon,
}

/**
 * 三态循环：跟随系统 → 亮色 → 暗色。做成循环而不是下拉，是因为它在顶栏里只占
 * 一个图标位，而三个状态用图标就能说清楚。
 */
export function ThemeToggle() {
  const [preference, setPreference] = useState<ThemePreference>(() =>
    readStoredTheme(),
  )

  useEffect(() => {
    applyThemePreference(preference)
  }, [preference])

  const handleClick = useCallback(() => {
    setPreference((current) => {
      const next = nextThemePreference(current)
      writeStoredTheme(next)
      return next
    })
  }, [])

  const Icon = icons[preference]
  const label = getThemeLabel(preference)

  return (
    <button
      className="theme-toggle"
      type="button"
      onClick={handleClick}
      title={`主题：${label}（点击切换）`}
      aria-label={`主题：${label}，点击切换`}
    >
      <Icon aria-hidden="true" size={15} strokeWidth={1.8} />
    </button>
  )
}
