export type AuditLogQuery = {
  page?: number
  pageSize?: number
  resourceType?: string
  resourceId?: string
}

export function buildAuditLogsPath(
  options: AuditLogQuery = {},
): string {
  const query = new URLSearchParams({
    page: String(options.page ?? 1),
    page_size: String(options.pageSize ?? 20),
  })
  const resourceType = options.resourceType?.trim()
  const resourceId = options.resourceId?.trim()

  if (resourceType) {
    query.set('resource_type', resourceType)
  }

  if (resourceId) {
    query.set('resource_id', resourceId)
  }

  return `/audit-logs?${query.toString()}`
}
