import { apiRequest } from '../../api/client.ts'

export type HealthData = {
  status: 'ok'
  service: string
  version: string
}

export type DependencyHealthItem = {
  status: string
  latency_ms: number | null
  error?: string
  model?: string
  collections?: number
  transport?: string
  profiles?: Record<string, DependencyHealthItem>
}

export type DependencyHealthData = {
  status: 'ok' | 'unhealthy'
  dependencies: Record<string, DependencyHealthItem>
}

export function getHealth(
  signal?: AbortSignal,
): Promise<HealthData> {
  return apiRequest<HealthData>('/health', {
    signal,
  })
}

export function getDependencyHealth(
  signal?: AbortSignal,
): Promise<DependencyHealthData> {
  return apiRequest<DependencyHealthData>('/health/dependencies', {
    signal,
    acceptSuccessEnvelopeOnErrorStatus: true,
  })
}
