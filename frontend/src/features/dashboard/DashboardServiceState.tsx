import type { DependencyHealthData } from '../health/api'
import { getDependencyHealthEntries } from '../health/dependencyHealth'
import { DashboardIcon, type DashboardIconName } from './DashboardIcon'
import type { ResourceState, ResourceStatus } from './types'

const dependencyLabels: Record<string, string> = {
  postgres: 'PostgreSQL',
  neo4j: 'Neo4j',
  vector_store: '向量存储',
  llm: '模型服务',
}

type ServiceDisplayState = ResourceStatus | 'warning'

type BusinessService = {
  icon: DashboardIconName
  label: string
  path: string
  status: ServiceDisplayState
}

type DashboardServiceStateProps = {
  businessServices: BusinessService[]
  dependencies: ResourceState<DependencyHealthData>
}

function getServiceStateLabel(status: ServiceDisplayState): string {
  if (status === 'loading') return '检查中'
  if (status === 'success') return '正常'
  if (status === 'warning') return '降级'
  return '异常'
}

function getDependencyDisplayState(status: string): ServiceDisplayState {
  if (status === 'ok') return 'success'
  if (status === 'degraded' || status === 'not_configured') return 'warning'
  return 'error'
}

function ServiceItem({
  icon,
  label,
  path,
  status,
  title,
}: BusinessService & { title?: string }) {
  return (
    <div className="dashboard-service-item">
      <span className="dashboard-service-item__icon">
        <DashboardIcon name={icon} />
      </span>
      <span className="dashboard-service-item__identity">
        <strong>{label}</strong>
        <code>{path}</code>
      </span>
      <span
        className={`dashboard-service-item__state dashboard-service-item__state--${status}`}
        title={title}
      >
        <i aria-hidden="true" />
        {getServiceStateLabel(status)}
      </span>
    </div>
  )
}

export function DashboardServiceState({
  businessServices,
  dependencies,
}: DashboardServiceStateProps) {
  return (
    <section className="workspace-panel dashboard-service-state">
      <div className="dashboard-panel-heading">
        <div>
          <h3>数据服务状态</h3>
          <p>业务接口与外部依赖相互独立展示。</p>
        </div>
      </div>
      <div className="dashboard-service-list">
        {businessServices.map((service) => (
          <ServiceItem key={service.path} {...service} />
        ))}

        {dependencies.status !== 'success' ? (
          <ServiceItem
            icon="quality"
            label="外部依赖"
            path="/health/dependencies"
            status={dependencies.status}
          />
        ) : (
          getDependencyHealthEntries(dependencies.data).map(([name, dependency]) => {
            const status = getDependencyDisplayState(dependency.status)
            const latency =
              dependency.latency_ms === null
                ? '未配置'
                : `${Math.round(dependency.latency_ms)} ms`

            return (
              <ServiceItem
                key={name}
                icon="quality"
                label={dependencyLabels[name] ?? name}
                path={latency}
                status={status}
                title={dependency.error}
              />
            )
          })
        )}
      </div>
    </section>
  )
}
