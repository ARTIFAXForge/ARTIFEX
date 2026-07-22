export type ParsedMetricValue = {
  decimalPlaces: number
  prefix: string
  suffix: string
  target: number
}

const numericMetricPattern = /^([^\d+-]*)([+-]?\d+(?:\.\d+)?)(.*)$/

export function parseMetricValue(value: string): ParsedMetricValue | null {
  const match = value.match(numericMetricPattern)

  if (!match) {
    return null
  }

  const [, prefix, numericValue, suffix] = match
  const target = Number(numericValue)

  if (!Number.isFinite(target)) {
    return null
  }

  return {
    decimalPlaces: numericValue.split('.')[1]?.length ?? 0,
    prefix,
    suffix,
    target,
  }
}

export function formatMetricProgress(
  metric: ParsedMetricValue,
  progress: number,
): string {
  const boundedProgress = Math.min(Math.max(progress, 0), 1)
  const currentValue = metric.target * boundedProgress
  const normalizedValue = Object.is(currentValue, -0)
    ? 0
    : currentValue

  return `${metric.prefix}${normalizedValue.toFixed(metric.decimalPlaces)}${metric.suffix}`
}

export function getMetricAnimationDuration(target: number): number {
  return Math.min(
    1_100,
    720 + Math.log10(Math.abs(target) + 1) * 170,
  )
}
