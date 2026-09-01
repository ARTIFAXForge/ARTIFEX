import { readLanguagePreference, type LanguagePreference } from '../../features/settings/settingsPreferences.ts'

/**
 * 看板类页面共用的取值格式化。
 *
 * 一条贯穿全部函数的规则：**分母为 0 或取值缺失时输出 `—`，绝不输出 0%**。
 * 服务端在算不出比率时返回 `null`，把它渲染成 0% 就是替服务端编造了一个结论。
 */

export const EM_DASH = '—'

/** 只需要分子分母两个字段，因此这里用结构类型，不依赖任何 feature 的响应类型。 */
export type FractionLike = {
  numerator: number
  denominator: number
}

export function formatInteger(
  value: number | null | undefined,
  locale: LanguagePreference = readLanguagePreference(),
): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return EM_DASH
  return value.toLocaleString(locale)
}

export function formatScore(value: number | null | undefined): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return EM_DASH
  return value.toFixed(1)
}

/** 只在 value 真的是有限数值时输出百分比；null 一律回落到 `—`，不写 0%。 */
export function formatPercent(
  value: number | null | undefined,
  digits = 1,
): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return EM_DASH
  return `${(value * 100).toFixed(digits)}%`
}

export function formatFraction(
  ratio: FractionLike | null | undefined,
): string {
  if (!ratio) return EM_DASH
  return `${formatInteger(ratio.numerator)} / ${formatInteger(ratio.denominator)}`
}

export function formatDateTime(
  value: string | null | undefined,
  locale: LanguagePreference = readLanguagePreference(),
): string {
  if (!value) return EM_DASH
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return EM_DASH
  return parsed.toLocaleString(locale, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function formatDayLabel(
  value: string,
  locale: LanguagePreference = readLanguagePreference(),
): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return EM_DASH
  return parsed.toLocaleDateString(locale, {
    month: '2-digit',
    day: '2-digit',
  })
}

export function textOrDash(value: string | null | undefined): string {
  const trimmed = value?.trim()
  return trimmed ? trimmed : EM_DASH
}

/** 分母为 0 时服务端给不出比率，界面必须说「不可用」而不是 0%。 */
export function hasComputableRatio(
  value: number | null | undefined,
  denominator: number | null | undefined,
): boolean {
  return (
    typeof value === 'number' &&
    Number.isFinite(value) &&
    typeof denominator === 'number' &&
    denominator > 0
  )
}
