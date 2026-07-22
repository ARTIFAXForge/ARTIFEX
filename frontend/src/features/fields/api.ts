import { apiRequest } from '../../api/client'

export type OccupationFieldStatus =
  | 'draft'
  | 'published'
  | 'archived'

export type OccupationField = {
  code: string
  display_name: string
  description: string | null
  status: OccupationFieldStatus
}

export type OccupationFieldPage = {
  items: OccupationField[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type GetOccupationFieldsOptions = {
  page?: number
  pageSize?: number
  status?: OccupationFieldStatus
  signal?: AbortSignal
}

export type CreateOccupationFieldInput = {
  code: string
  display_name: string
  description?: string
}

export type UpdateOccupationFieldInput = {
  display_name?: string
  description?: string | null
}

export function getOccupationFields(
  options: GetOccupationFieldsOptions = {},
): Promise<OccupationFieldPage> {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })

  if (options.status) {
    query.set('status', options.status)
  }

  return apiRequest<OccupationFieldPage>(
    `/fields?${query.toString()}`,
    { signal: options.signal },
  )
}

export function getOccupationField(
  code: string,
  signal?: AbortSignal,
): Promise<OccupationField> {
  return apiRequest<OccupationField>(
    `/fields/${encodeURIComponent(code)}`,
    { signal },
  )
}

export function createOccupationField(
  input: CreateOccupationFieldInput,
  signal?: AbortSignal,
): Promise<OccupationField> {
  return apiRequest<OccupationField>('/fields', {
    method: 'POST',
    body: JSON.stringify(input),
    signal,
  })
}

export function updateOccupationField(
  code: string,
  input: UpdateOccupationFieldInput,
  signal?: AbortSignal,
): Promise<OccupationField> {
  return apiRequest<OccupationField>(
    `/fields/${encodeURIComponent(code)}`,
    {
      method: 'PATCH',
      body: JSON.stringify(input),
      signal,
    },
  )
}

export function publishOccupationField(
  code: string,
  signal?: AbortSignal,
): Promise<OccupationField> {
  return apiRequest<OccupationField>(
    `/fields/${encodeURIComponent(code)}/publish`,
    { method: 'POST', signal },
  )
}

export function archiveOccupationField(
  code: string,
  signal?: AbortSignal,
): Promise<OccupationField> {
  return apiRequest<OccupationField>(
    `/fields/${encodeURIComponent(code)}/archive`,
    { method: 'POST', signal },
  )
}
