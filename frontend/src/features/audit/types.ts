export type AuditJsonPrimitive = string | number | boolean | null

export type AuditJsonValue =
  | AuditJsonPrimitive
  | AuditJsonObject
  | AuditJsonValue[]

export type AuditJsonObject = {
  [key: string]: AuditJsonValue
}

export type AuditLogItem = {
  audit_id: string
  actor_type: string | null
  actor_id: string | null
  action: string
  resource_type: string
  resource_id: string
  before_data: AuditJsonObject | null
  after_data: AuditJsonObject | null
  request_id: string | null
  created_at: string
}

export type AuditLogPage = {
  items: AuditLogItem[]
  page: number
  page_size: number
  total: number
  has_next: boolean
}

export type GetAuditLogsOptions = {
  page?: number
  pageSize?: number
  resourceType?: string
  resourceId?: string
  signal?: AbortSignal
}
