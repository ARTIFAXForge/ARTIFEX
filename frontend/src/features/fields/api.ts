import { apiRequest } from '../../api/client.ts'

const occupationFieldsPath = '/fields'

function getOccupationFieldPath(code: string): string {
  return `${occupationFieldsPath}/${encodeURIComponent(code)}`
}

export type OccupationFieldStatus =
  | 'draft'
  | 'needs_review'
  | 'approved'
  | 'rejected'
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
    `${occupationFieldsPath}?${query.toString()}`,
    { signal: options.signal },
  )
}

export function getOccupationField(
  code: string,
  signal?: AbortSignal,
): Promise<OccupationField> {
  return apiRequest<OccupationField>(
    getOccupationFieldPath(code),
    { signal },
  )
}

export function createOccupationField(
  input: CreateOccupationFieldInput,
  signal?: AbortSignal,
): Promise<OccupationField> {
  return apiRequest<OccupationField>(occupationFieldsPath, {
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
    getOccupationFieldPath(code),
    {
      method: 'PATCH',
      body: JSON.stringify(input),
      signal,
    },
  )
}
