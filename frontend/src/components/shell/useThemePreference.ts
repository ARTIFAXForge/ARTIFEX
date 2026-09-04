import { useSyncExternalStore } from 'react'

import {
  defaultThemePreference,
  readStoredTheme,
  subscribeThemePreference,
} from './theme'

export function useThemePreference() {
  return useSyncExternalStore(
    subscribeThemePreference,
    readStoredTheme,
    () => defaultThemePreference,
  )
}
