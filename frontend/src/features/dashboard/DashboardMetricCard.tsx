import {
  DashboardIcon,
  type DashboardIconName,
} from './DashboardIcon'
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
  tone?: DashboardMetricTone
  status: ResourceStatus
}

export function DashboardMetricCard({
  icon,
  label,
  value,
  detail,
  tone = 'default',
  status,
}: DashboardMetricCardProps) {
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
      <strong>{status === 'loading' ? '…' : value}</strong>
      <p>{status === 'error' ? '数据暂不可用' : detail}</p>
    </article>
  )
}
