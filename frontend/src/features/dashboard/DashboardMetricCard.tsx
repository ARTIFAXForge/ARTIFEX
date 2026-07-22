import {
  DashboardIcon,
  type DashboardIconName,
} from './DashboardIcon'
import { AnimatedMetricValue } from './AnimatedMetricValue'
import type { ResourceStatus } from './types'

export type DashboardMetricTone =
  | 'default'
  | 'success'
  | 'warning'
  | 'danger'
  | 'info'

type DashboardMetricCardProps = {
  icon: DashboardIconName
  label: string
  value: string
  detail: string
  animationDelay?: number
  tone?: DashboardMetricTone
  status: ResourceStatus
}

export function DashboardMetricCard({
  icon,
  label,
  value,
  detail,
  animationDelay = 0,
  tone = 'default',
  status,
}: DashboardMetricCardProps) {
  const displayedValue = status === 'loading' ? '…' : value

  return (
    <article
      className={`dashboard-metric dashboard-metric--${tone}`}
      aria-busy={status === 'loading'}
    >
      <div className="dashboard-metric__heading">
        <span className="dashboard-metric__icon">
          <DashboardIcon name={icon} />
        </span>
        <span>{label}</span>
      </div>
      <AnimatedMetricValue
        key={`${status}:${displayedValue}`}
        animate={status === 'success'}
        delay={animationDelay}
        value={displayedValue}
      />
      <p>{status === 'error' ? '数据暂不可用' : detail}</p>
    </article>
  )
}
