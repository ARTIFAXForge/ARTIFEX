import { apiRequest } from '../../api/client'
import { buildAuditLogsPath } from './auditQuery'
import type {
  AuditLogPage,
  GetAuditLogsOptions,
} from './types'

export function getAuditLogs(
  options: GetAuditLogsOptions = {},
): Promise<AuditLogPage> {
  return apiRequest<AuditLogPage>(buildAuditLogsPath(options), {
    signal: options.signal,
  })
}

export type {
  AuditJsonObject,
  AuditJsonValue,
  AuditLogItem,
  AuditLogPage,
  GetAuditLogsOptions,
} from './types'
