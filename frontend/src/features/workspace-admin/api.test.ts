import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'

import {
  setApiRequestContext,
  type ApiResponse,
} from '../../api/client.ts'
import {
  buildOrganizationWorkspacesPath,
  createWorkspace,
  getOrganizations,
} from './api.ts'
import type { OrganizationSummary, WorkspaceDetail } from './types.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
  setApiRequestContext({ csrfToken: null, workspaceId: null })
})

function workspaceResponse(data: WorkspaceDetail): Response {
  const payload: ApiResponse<WorkspaceDetail> = {
    success: true,
    data,
    error: null,
    meta: {
      request_id: 'request_workspace_create',
      timestamp: '2026-09-01T08:00:00Z',
    },
  }
  return new Response(JSON.stringify(payload), {
    status: 201,
    headers: { 'Content-Type': 'application/json' },
  })
}

describe('workspace creation API', () => {
  it('reads the authoritative Organization creation permission', async () => {
    let requestedUrl = ''
    let requestedInit: RequestInit | undefined
    const organizations: OrganizationSummary[] = [
      {
        organization_id: 'org/1',
        name: 'ARTIFEX',
        slug: 'artifex',
        role: 'member',
        can_create_workspace: false,
        workspaces: [],
      },
    ]
    globalThis.fetch = (async (input, init) => {
      requestedUrl = String(input)
      requestedInit = init
      const payload: ApiResponse<OrganizationSummary[]> = {
        success: true,
        data: organizations,
        error: null,
        meta: {
          request_id: 'request_organizations',
          timestamp: '2026-09-01T08:00:00Z',
        },
      }
      return new Response(JSON.stringify(payload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }) as typeof fetch
    const controller = new AbortController()

    const listed = await getOrganizations(controller.signal)

    assert.equal(requestedUrl, '/api/v1/organizations')
    assert.equal(requestedInit?.method, undefined)
    assert.equal(requestedInit?.credentials, 'include')
    assert.equal(requestedInit?.signal, controller.signal)
    assert.equal(listed[0]?.can_create_workspace, false)
  })

  it('encodes the Organization identifier in the runtime path', () => {
    assert.equal(
      buildOrganizationWorkspacesPath('org/华东'),
      '/organizations/org%2F%E5%8D%8E%E4%B8%9C/workspaces',
    )
  })

  it('posts CreateWorkspaceRequest with CSRF and the caller-owned Idempotency-Key', async () => {
    let requestedUrl = ''
    let requestedInit: RequestInit | undefined
    globalThis.fetch = (async (input, init) => {
      requestedUrl = String(input)
      requestedInit = init
      return workspaceResponse({
        workspace_id: 'ws_2',
        organization_id: 'org/1',
        name: '校园招聘',
        slug: 'campus-recruiting',
        reviewer_can_run_agent: false,
        role: 'owner',
      })
    }) as typeof fetch
    setApiRequestContext({
      csrfToken: 'csrf_workspace_create',
      workspaceId: 'ws_current',
    })
    const controller = new AbortController()

    const created = await createWorkspace(
      'org/1',
      { name: '校园招聘' },
      {
        idempotencyKey: 'workspace-create-request-01',
        signal: controller.signal,
      },
    )

    assert.equal(
      requestedUrl,
      '/api/v1/organizations/org%2F1/workspaces',
    )
    assert.equal(requestedInit?.method, 'POST')
    assert.equal(requestedInit?.credentials, 'include')
    assert.equal(requestedInit?.signal, controller.signal)
    assert.deepEqual(JSON.parse(String(requestedInit?.body)), {
      name: '校园招聘',
    })
    const headers = new Headers(requestedInit?.headers)
    assert.equal(headers.get('Content-Type'), 'application/json')
    assert.equal(headers.get('Idempotency-Key'), 'workspace-create-request-01')
    assert.equal(headers.get('X-CSRF-Token'), 'csrf_workspace_create')
    assert.equal(headers.get('X-Workspace-ID'), 'ws_current')
    assert.equal(created.workspace_id, 'ws_2')
    assert.equal(created.role, 'owner')
  })
})
