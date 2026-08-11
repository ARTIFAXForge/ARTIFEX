import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { buildAuditLogsPath } from './auditQuery.ts'

describe('audit log runtime query', () => {
  it('uses the shared pagination defaults', () => {
    assert.equal(
      buildAuditLogsPath(),
      '/audit-logs?page=1&page_size=20',
    )
  })

  it('trims and encodes both resource filters', () => {
    assert.equal(
      buildAuditLogsPath({
        page: 2,
        pageSize: 50,
        resourceType: ' job_version ',
        resourceId: 'jv/AI 001',
      }),
      '/audit-logs?page=2&page_size=50&resource_type=job_version&resource_id=jv%2FAI+001',
    )
  })

  it('omits blank optional filters', () => {
    assert.equal(
      buildAuditLogsPath({
        resourceType: ' ',
        resourceId: '\n',
      }),
      '/audit-logs?page=1&page_size=20',
    )
  })
})
