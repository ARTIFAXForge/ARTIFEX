import { useSyncExternalStore } from 'react'

import {
  readLanguagePreference,
  subscribeLanguagePreference,
  type LanguagePreference,
} from './settingsPreferences'

export function useLanguagePreference(): LanguagePreference {
  return useSyncExternalStore(
    subscribeLanguagePreference,
    readLanguagePreference,
    () => 'zh-CN',
  )
}
