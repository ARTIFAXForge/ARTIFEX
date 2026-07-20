import { apiRequest } from '../../api/client'

export type HealthData = {
  status: 'ok'
  service: string
  version: string
}

export function getHealth(
  signal?: AbortSignal,
): Promise<HealthData> {
  return apiRequest<HealthData>('/health', {
    signal,
  })
}