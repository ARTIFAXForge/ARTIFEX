import {
  getSuccessRateBand,
  type SuccessRateBand,
} from './successRate'

type SuccessRateGaugeProps = {
  value: number | null
}

const centerX = 120
const centerY = 112
const radius = 78

const successRateBandLabels: Record<SuccessRateBand, string> = {
  empty: '暂无数据',
  low: '偏低',
  medium: '一般',
  good: '良好',
  excellent: '优秀',
}

const gaugeSegments = [
  { start: 0, end: 59, band: 'low' },
  { start: 61, end: 79, band: 'medium' },
  { start: 81, end: 89, band: 'good' },
  { start: 91, end: 100, band: 'excellent' },
] as const

function clampSuccessRate(value: number): number {
  return Math.min(Math.max(value, 0), 100)
}

function getGaugePoint(percent: number) {
  const angle = (180 + percent * 1.8) * (Math.PI / 180)

  return {
    x: centerX + radius * Math.cos(angle),
    y: centerY + radius * Math.sin(angle),
  }
}

function getGaugeArc(start: number, end: number): string {
  const startPoint = getGaugePoint(start)
  const endPoint = getGaugePoint(end)

  return [
    `M ${startPoint.x} ${startPoint.y}`,
    `A ${radius} ${radius} 0 0 1 ${endPoint.x} ${endPoint.y}`,
  ].join(' ')
}

export function SuccessRateGauge({ value }: SuccessRateGaugeProps) {
  const normalizedValue = value === null ? null : clampSuccessRate(value)
  const band = getSuccessRateBand(normalizedValue)
  const label = successRateBandLabels[band]
  const needleAngle =
    normalizedValue === null ? null : -90 + normalizedValue * 1.8
  const accessibleLabel =
    normalizedValue === null
      ? 'JD 条目成功率暂无数据'
      : `JD 条目成功率 ${normalizedValue}%，质量等级${label}`

  return (
    <figure className="success-rate-gauge">
      <svg
        viewBox="0 0 240 150"
        role="img"
        aria-label={accessibleLabel}
      >
        <path
          className="success-rate-gauge__track"
          d={getGaugeArc(0, 100)}
        />
        {gaugeSegments.map((segment) => (
          <path
            className={
              'success-rate-gauge__segment ' +
              `success-rate-gauge__segment--${segment.band}`
            }
            d={getGaugeArc(segment.start, segment.end)}
            key={segment.band}
          />
        ))}
        <g className="success-rate-gauge__scale" aria-hidden="true">
          <text x="31" y="126">0</text>
          <text x="198" y="126">100</text>
        </g>
        {needleAngle !== null && (
          <g
            className={
              'success-rate-gauge__needle ' +
              `success-rate-gauge__needle--${band}`
            }
            transform={`rotate(${needleAngle} ${centerX} ${centerY})`}
            aria-hidden="true"
          >
            <path d="M 116.5 112 L 120 43 L 123.5 112 Z" />
          </g>
        )}
        <circle
          className={`success-rate-gauge__hub success-rate-gauge__hub--${band}`}
          cx={centerX}
          cy={centerY}
          r="6"
          aria-hidden="true"
        />
        <text
          className={`success-rate-gauge__value success-rate-gauge__value--${band}`}
          x={centerX}
          y="139"
          textAnchor="middle"
        >
          {normalizedValue === null ? '—' : `${normalizedValue}%`}
        </text>
      </svg>
      <figcaption>
        <span
          className={`success-rate-gauge__level success-rate-gauge__level--${band}`}
        >
          <i aria-hidden="true" />
          {label}
        </span>
        <small>已完成任务口径</small>
      </figcaption>
    </figure>
  )
}
