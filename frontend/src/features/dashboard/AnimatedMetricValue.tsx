import { useEffect, useState, type CSSProperties } from 'react'
import {
  formatMetricProgress,
  getMetricAnimationDuration,
  parseMetricValue,
} from './metricValue'

type AnimatedMetricValueProps = {
  animate: boolean
  delay: number
  value: string
}

function easeOutQuart(progress: number): number {
  return 1 - (1 - progress) ** 4
}

export function AnimatedMetricValue({
  animate,
  delay,
  value,
}: AnimatedMetricValueProps) {
  const parsedValue = parseMetricValue(value)
  const [prefersReducedMotion] = useState(() =>
    typeof window !== 'undefined'
      ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
      : true,
  )
  const shouldAnimate =
    animate && parsedValue !== null && !prefersReducedMotion
  const [displayValue, setDisplayValue] = useState(() =>
    shouldAnimate && parsedValue
      ? formatMetricProgress(parsedValue, 0)
      : value,
  )

  useEffect(() => {
    const metric = parseMetricValue(value)

    if (!shouldAnimate || !metric) {
      return
    }

    let animationFrame = 0
    let startTime: number | null = null
    const duration = getMetricAnimationDuration(metric.target)

    const startTimer = window.setTimeout(() => {
      const updateValue = (timestamp: number) => {
        startTime ??= timestamp

        const progress = Math.min((timestamp - startTime) / duration, 1)
        setDisplayValue(
          formatMetricProgress(metric, easeOutQuart(progress)),
        )

        if (progress < 1) {
          animationFrame = window.requestAnimationFrame(updateValue)
        }
      }

      animationFrame = window.requestAnimationFrame(updateValue)
    }, delay)

    return () => {
      window.clearTimeout(startTimer)
      window.cancelAnimationFrame(animationFrame)
    }
  }, [delay, shouldAnimate, value])

  return (
    <strong
      className={
        'dashboard-metric__value' +
        (shouldAnimate ? ' dashboard-metric__value--animated' : '')
      }
      style={
        { '--dashboard-metric-delay': `${delay}ms` } as CSSProperties
      }
      aria-label={value}
      aria-live="polite"
      aria-atomic="true"
    >
      <span aria-hidden="true">{displayValue}</span>
    </strong>
  )
}
