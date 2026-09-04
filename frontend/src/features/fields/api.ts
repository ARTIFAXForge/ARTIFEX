import { apiRequest } from '../../api/client.ts'
import { collectPaginatedItems } from '../../api/pagination.ts'

const occupationFieldsPath = '/fields'

function getOccupationFieldPath(code: string): string {
  return `${occupationFieldsPath}/${encodeURIComponent(code)}`
}

export type ReviewStatus =
  | 'draft'
  | 'needs_review'
  | 'published'
  | 'archived'
  | 'approved'
  | 'rejected'

/** The API may return the complete ReviewStatus enum even though the UI has two live states. */
export type OccupationFieldStatus = ReviewStatus

export type OccupationFieldLifecycleStatus =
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

export type OccupationFieldArchiveResult = {
  resource_type: 'occupation_field'
  resource_id: string
  status: 'archived'
}

export type OccupationFieldUnarchiveResult = {
  resource_type: 'occupation_field'
  resource_id: string
  status: 'published' | 'active'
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

export function getAllOccupationFields(
  options: Omit<GetOccupationFieldsOptions, 'page'> = {},
): Promise<OccupationField[]> {
  const signal = options.signal ?? new AbortController().signal
  return collectPaginatedItems({
    signal,
    loadPage: (page, nextSignal) => getOccupationFields({
      ...options,
      page,
      pageSize: options.pageSize ?? 100,
      signal: nextSignal,
    }),
  })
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

export function archiveOccupationField(
  code: string,
  signal?: AbortSignal,
): Promise<OccupationFieldArchiveResult> {
  return apiRequest<OccupationFieldArchiveResult>(
    `${getOccupationFieldPath(code)}/archive`,
    { method: 'POST', signal },
  )
}

export function unarchiveOccupationField(
  code: string,
  signal?: AbortSignal,
): Promise<OccupationFieldUnarchiveResult> {
  return apiRequest<OccupationFieldUnarchiveResult>(
    `${getOccupationFieldPath(code)}/unarchive`,
    { method: 'POST', signal },
  )
}
