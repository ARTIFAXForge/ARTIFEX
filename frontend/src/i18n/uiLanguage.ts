import { useCallback, useMemo } from 'react'

import { useLanguagePreference } from '../features/settings/useLanguagePreference'
import type { LanguagePreference } from '../features/settings/settingsPreferences'

export function pickUiText(
  language: LanguagePreference,
  chinese: string,
  english: string,
): string {
  return language === 'en-US' ? english : chinese
}

export function useUiLanguage() {
  const language = useLanguagePreference()
  const text = useCallback(
    (chinese: string, english: string) => pickUiText(language, chinese, english),
    [language],
  )

  return useMemo(() => ({
    english: language === 'en-US',
    language,
    locale: language,
    text,
  }), [language, text])
}

