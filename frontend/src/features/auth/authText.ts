import { readLanguagePreference } from '../settings/settingsPreferences.ts'

/**
 * 认证链路里非 React 代码（authState、AuthProvider 的纯函数）用的文案选择器。
 * 每次调用都读一次语言偏好，而不是在模块求值时定型，切换语言后立即生效。
 */
export function authText(chinese: string, english: string): string {
  return readLanguagePreference() === 'en-US' ? english : chinese
}
