export type LanguagePreference = 'zh-CN' | 'en-US'
export type AccentPreference = 'blue' | 'graphite' | 'forest' | 'violet'

const languageStorageKey = 'artifex:language'
const accentStorageKey = 'artifex:accent'
const languageChangeEvent = 'artifex:language-change'

export function readLanguagePreference(): LanguagePreference {
  try {
    return window.localStorage.getItem(languageStorageKey) === 'en-US'
      ? 'en-US'
      : 'zh-CN'
  } catch {
    return 'zh-CN'
  }
}

export function writeLanguagePreference(value: LanguagePreference): void {
  try {
    window.localStorage.setItem(languageStorageKey, value)
  } catch {
    // A private browsing context can reject storage; the in-memory selection
    // still remains useful for the current dialog.
  }

  applyLanguagePreference(value)
  window.dispatchEvent(new CustomEvent<LanguagePreference>(languageChangeEvent, {
    detail: value,
  }))
}

export function applyLanguagePreference(value: LanguagePreference): void {
  document.documentElement.lang = value
  document.documentElement.dataset.artifexLanguage = value
}

export function subscribeLanguagePreference(
  listener: () => void,
): () => void {
  function handleStorage(event: StorageEvent) {
    if (event.key !== languageStorageKey) return
    applyLanguagePreference(readLanguagePreference())
    listener()
  }

  window.addEventListener(languageChangeEvent, listener)
  window.addEventListener('storage', handleStorage)
  return () => {
    window.removeEventListener(languageChangeEvent, listener)
    window.removeEventListener('storage', handleStorage)
  }
}

export function readAccentPreference(): AccentPreference {
  try {
    const value = window.localStorage.getItem(accentStorageKey)
    // Migrate the previous warm accent to the neutral palette without
    // changing the user's saved preference into a visible brown surface.
    if (value === 'clay') return 'graphite'
    return value === 'blue'
      || value === 'graphite'
      || value === 'forest'
      || value === 'violet'
      ? value
      : 'graphite'
  } catch {
    return 'graphite'
  }
}

export function writeAccentPreference(value: AccentPreference): void {
  try {
    window.localStorage.setItem(accentStorageKey, value)
  } catch {
    // The current tab still receives the chosen CSS variables.
  }
}

export function applyAccentPreference(value: AccentPreference): void {
  if (value === 'blue') {
    document.documentElement.removeAttribute('data-artifex-accent')
    return
  }

  document.documentElement.dataset.artifexAccent = value
}
