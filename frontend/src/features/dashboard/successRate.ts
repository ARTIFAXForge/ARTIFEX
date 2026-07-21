export type SuccessRateBand =
  | 'empty'
  | 'low'
  | 'medium'
  | 'good'
  | 'excellent'

export function getSuccessRateBand(
  value: number | null | undefined,
): SuccessRateBand {
  if (value === null || value === undefined) {
    return 'empty'
  }

  const normalizedValue = Math.min(Math.max(value, 0), 100)

  if (normalizedValue < 60) {
    return 'low'
  }

  if (normalizedValue < 80) {
    return 'medium'
  }

  if (normalizedValue < 90) {
    return 'good'
  }

  return 'excellent'
}
