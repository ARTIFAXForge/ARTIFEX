import assert from 'node:assert/strict'
import { spawn, type ChildProcess } from 'node:child_process'
import { createServer } from 'node:net'
import { setTimeout as delay } from 'node:timers/promises'
import { test } from 'node:test'

type ApiEnvelope<T> = {
  success: boolean
  data: T
  error: { code: string; message: string } | null
}

type SessionData = {
  user_id: string
  email: string | null
  display_name: string
  csrf_token: string
  expires_at: string
  requires_bootstrap_completion: boolean
}

type WorkspaceAccess = {
  organization_id: string
  organization_name: string
  workspace_id: string
  workspace_name: string
  role: string
}

type CurrentUserData = {
  user_id: string
  email: string | null
  display_name: string
  bootstrap_restricted: boolean
  workspaces: WorkspaceAccess[]
}

type AuthMethodsData = {
  methods: Array<{
    id: 'password'
    type: 'local'
    display_name: string
  }>
}

type AuthContext = {
  cookie: string
  csrfToken: string
  workspaceId: string
}

type ReviewItemData = {
  resource_type: 'job_version' | 'skill' | 'occupation_field'
  resource_id: string
  status: string
  allowed_actions: string[]
}

type ReviewItemPageData = {
  items: ReviewItemData[]
}

type ReviewTransitionData = {
  resource_type: ReviewItemData['resource_type']
  resource_id: string
  action: string
  from_status: string
  status: string
  allowed_actions: string[]
  audit_id: string
}

type AuditItemData = {
  audit_id: string
  actor_type: string
  actor_id: string | null
  action: string
  resource_type: string
  resource_id: string
  before_data: Record<string, unknown> | null
  after_data: Record<string, unknown> | null
  request_id: string | null
  created_at: string
}

type AuditLogPageData = {
  items: AuditItemData[]
}

const previewOwner = {
  email: 'owner@example.com',
  password: 'preview-owner-password',
}

const previewReviewer = {
  email: 'reviewer@example.com',
  password: 'preview-reviewer-password',
}

const previewDataManager = {
  email: 'data-manager@example.com',
  password: 'preview-data-manager-password',
}

const previewUnassigned = {
  email: 'unassigned@example.com',
  password: 'preview-unassigned-password',
}

async function reservePort(): Promise<number> {
  const probe = createServer()
  await new Promise<void>((resolve) => probe.listen(0, '127.0.0.1', resolve))
  const address = probe.address()
  assert(address && typeof address !== 'string')
  await new Promise<void>((resolve, reject) =>
    probe.close((error) => (error ? reject(error) : resolve())),
  )
  return address.port
}

async function startPreviewServer(): Promise<{
  baseUrl: string
  child: ChildProcess
}> {
  const port = await reservePort()
  const child = spawn(process.execPath, ['mocks/server.mjs', String(port)], {
    cwd: process.cwd(),
    stdio: 'ignore',
  })
  const baseUrl = `http://127.0.0.1:${port}/api/v1`

  for (let attempt = 0; attempt < 40; attempt += 1) {
    if (child.exitCode !== null) throw new Error('Preview API exited before startup')
    try {
      const response = await fetch(`${baseUrl}/health`)
      if (response.ok) return { baseUrl, child }
    } catch {
      // The listener may still be starting.
    }
    await delay(25)
  }

  child.kill()
  throw new Error('Preview API did not start in time')
}

async function request<T>(
  baseUrl: string,
  path: string,
  init?: RequestInit,
): Promise<{ response: Response; payload: ApiEnvelope<T> }> {
  const headers = new Headers(init?.headers)
  if (init?.body && !headers.has('content-type')) {
    headers.set('content-type', 'application/json')
  }
  const response = await fetch(`${baseUrl}${path}`, {
    ...init,
    headers,
  })
  return {
    response,
    payload: (await response.json()) as ApiEnvelope<T>,
  }
}

function responseCookie(response: Response): string {
  const setCookie = response.headers.get('set-cookie')
  assert.ok(setCookie, 'response must set the preview session cookie')
  return setCookie.split(';', 1)[0]
}

async function loginPreview(
  baseUrl: string,
  credentials = previewOwner,
): Promise<{ auth: AuthContext; response: Response; data: SessionData }> {
  const login = await request<SessionData>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify(credentials),
  })
  assert.equal(login.response.status, 200)
  const me = await request<CurrentUserData>(baseUrl, '/auth/me', {
    headers: { Cookie: responseCookie(login.response) },
  })
  assert.equal(me.response.status, 200)
  assert.ok(me.payload.data.workspaces[0])
  return {
    auth: {
      cookie: responseCookie(login.response),
      csrfToken: login.payload.data.csrf_token,
      workspaceId: me.payload.data.workspaces[0].workspace_id,
    },
    response: login.response,
    data: login.payload.data,
  }
}

function authenticatedInit(
  auth: AuthContext,
  init: RequestInit = {},
): RequestInit {
  const headers = new Headers(init.headers)
  headers.set('Cookie', auth.cookie)
  headers.set('X-Workspace-ID', auth.workspaceId)
  const method = (init.method ?? 'GET').toUpperCase()
  if (!['GET', 'HEAD', 'OPTIONS', 'TRACE'].includes(method)) {
    headers.set('X-CSRF-Token', auth.csrfToken)
  }
  return { ...init, headers }
}

function businessRequest<T>(
  baseUrl: string,
  path: string,
  auth: AuthContext,
  init?: RequestInit,
): Promise<{ response: Response; payload: ApiEnvelope<T> }> {
  return request<T>(baseUrl, path, authenticatedInit(auth, init))
}

test('preview auth uses a real cookie, restores the session, scopes workspaces and revokes logout', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  const methods = await request<AuthMethodsData>(baseUrl, '/auth/methods')
  assert.equal(methods.response.status, 200)
  assert.deepEqual(
    methods.payload.data.methods.map((method) => method.id),
    ['password'],
  )

  const removedProviders = await request<unknown>(baseUrl, '/auth/providers')
  assert.equal(removedProviders.response.status, 404)
  assert.equal(removedProviders.payload.error?.code, 'HTTP_404')

  const unauthorizedMe = await request<unknown>(baseUrl, '/auth/me')
  assert.equal(unauthorizedMe.response.status, 401)
  assert.equal(unauthorizedMe.payload.error?.code, 'HTTP_401')

  const wrongKnown = await request<unknown>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify({ ...previewOwner, password: 'wrong-password' }),
  })
  const wrongUnknown = await request<unknown>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email: 'missing@example.com', password: 'wrong-password' }),
  })
  assert.equal(wrongKnown.response.status, 401)
  assert.equal(wrongUnknown.response.status, 401)
  assert.equal(wrongKnown.payload.error?.message, '邮箱或密码错误')
  assert.equal(wrongUnknown.payload.error?.message, wrongKnown.payload.error?.message)

  const invalidEmail = await request<unknown>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email: 'not-an-email', password: 'password' }),
  })
  const extraField = await request<unknown>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify({ ...previewOwner, actor_id: 'spoofed' }),
  })
  assert.equal(invalidEmail.response.status, 400)
  assert.equal(invalidEmail.payload.error?.code, 'VALIDATION_ERROR')
  assert.equal(extraField.response.status, 400)
  assert.equal(extraField.payload.error?.code, 'VALIDATION_ERROR')

  const login = await loginPreview(baseUrl)
  const setCookie = login.response.headers.get('set-cookie') ?? ''
  assert.match(setCookie, /^artifex_session=[^;]+;/)
  assert.match(setCookie, /Path=\/api\/v1/i)
  assert.match(setCookie, /HttpOnly/i)
  assert.match(setCookie, /SameSite=Lax/i)
  assert.match(setCookie, /Expires=/i)
  assert.equal(login.data.requires_bootstrap_completion, false)

  const recovered = await request<CurrentUserData>(baseUrl, '/auth/me', {
    headers: { Cookie: login.auth.cookie },
  })
  assert.equal(recovered.response.status, 200)
  assert.equal(recovered.payload.data.email, previewOwner.email)
  assert.equal(recovered.payload.data.workspaces.length, 2)

  const noSession = await request<unknown>(baseUrl, '/data-sources', {
    headers: { 'X-Workspace-ID': login.auth.workspaceId },
  })
  assert.equal(noSession.response.status, 401)

  const noWorkspace = await request<unknown>(baseUrl, '/data-sources', {
    headers: { Cookie: login.auth.cookie },
  })
  assert.equal(noWorkspace.response.status, 400)
  assert.equal(noWorkspace.payload.error?.message, '缺少 Workspace 标识')

  const foreignWorkspace = await request<unknown>(baseUrl, '/data-sources', {
    headers: {
      Cookie: login.auth.cookie,
      'X-Workspace-ID': 'ws_preview_foreign',
    },
  })
  assert.equal(foreignWorkspace.response.status, 403)

  const scoped = await businessRequest<{ items: unknown[] }>(
    baseUrl,
    '/data-sources',
    login.auth,
  )
  assert.equal(scoped.response.status, 200)

  const missingCsrf = await request<unknown>(baseUrl, '/data-sources', {
    method: 'POST',
    headers: {
      Cookie: login.auth.cookie,
      'X-Workspace-ID': login.auth.workspaceId,
    },
    body: JSON.stringify({
      name: '缺少 CSRF 的来源',
      source_type: 'manual',
      trust_level: 'medium',
    }),
  })
  assert.equal(missingCsrf.response.status, 403)
  assert.equal(missingCsrf.payload.error?.message, 'CSRF 令牌无效')

  const rejectedLogout = await request<unknown>(baseUrl, '/auth/logout', {
    method: 'POST',
    headers: { Cookie: login.auth.cookie },
  })
  assert.equal(rejectedLogout.response.status, 403)

  const logout = await fetch(`${baseUrl}/auth/logout`, {
    method: 'POST',
    headers: {
      Cookie: login.auth.cookie,
      'X-CSRF-Token': login.auth.csrfToken,
    },
  })
  assert.equal(logout.status, 204)
  assert.match(logout.headers.get('set-cookie') ?? '', /Max-Age=0/i)

  const afterLogoutMe = await request<unknown>(baseUrl, '/auth/me', {
    headers: { Cookie: login.auth.cookie },
  })
  assert.equal(afterLogoutMe.response.status, 401)
  const afterLogoutBusiness = await request<unknown>(baseUrl, '/data-sources', {
    headers: {
      Cookie: login.auth.cookie,
      'X-Workspace-ID': login.auth.workspaceId,
    },
  })
  assert.equal(afterLogoutBusiness.response.status, 401)
})

test('preview login returns Retry-After on the sixth failed attempt', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  for (let attempt = 1; attempt <= 5; attempt += 1) {
    const failed = await request<unknown>(baseUrl, '/auth/login', {
      method: 'POST',
      body: JSON.stringify({
        email: 'limited@example.com',
        password: `wrong-password-${attempt}`,
      }),
    })
    assert.equal(failed.response.status, 401)
  }

  const limited = await request<unknown>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify({
      email: 'limited@example.com',
      password: 'wrong-password-6',
    }),
  })
  assert.equal(limited.response.status, 429)
  assert.equal(limited.response.headers.get('retry-after'), '900')
  assert.equal(limited.payload.error?.code, 'HTTP_429')
})

test('preview keeps an authenticated account without workspaces able to restore and log out', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  const login = await request<SessionData>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify(previewUnassigned),
  })
  assert.equal(login.response.status, 200)
  assert.equal(login.payload.data.email, previewUnassigned.email)
  assert.equal(login.payload.data.requires_bootstrap_completion, false)

  const cookie = responseCookie(login.response)
  const me = await request<CurrentUserData>(baseUrl, '/auth/me', {
    headers: { Cookie: cookie },
  })
  assert.equal(me.response.status, 200)
  assert.equal(me.payload.data.email, previewUnassigned.email)
  assert.deepEqual(me.payload.data.workspaces, [])

  const logout = await fetch(`${baseUrl}/auth/logout`, {
    method: 'POST',
    headers: {
      Cookie: cookie,
      'X-CSRF-Token': login.payload.data.csrf_token,
    },
  })
  assert.equal(logout.status, 204)
  assert.match(logout.headers.get('set-cookie') ?? '', /Max-Age=0/i)

  const afterLogout = await request<unknown>(baseUrl, '/auth/me', {
    headers: { Cookie: cookie },
  })
  assert.equal(afterLogout.response.status, 401)
})

test('preview bootstrap replaces the restricted session and refreshes current user data', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  const login = await loginPreview(baseUrl, {
    email: 'bootstrap-owner@example.com',
    password: 'preview-bootstrap-password',
  })
  assert.equal(login.data.requires_bootstrap_completion, true)

  const restrictedBusiness = await request<unknown>(baseUrl, '/data-sources', {
    headers: {
      Cookie: login.auth.cookie,
      'X-Workspace-ID': login.auth.workspaceId,
    },
  })
  assert.equal(restrictedBusiness.response.status, 403)
  assert.match(restrictedBusiness.payload.error?.message ?? '', /首次登录/)

  const bootstrapPayload = {
    email: 'first.owner@example.com',
    password: 'new-preview-owner-password',
    display_name: '首位 Owner',
    organization_name: '岗位智能组织',
    workspace_name: '生产工作区',
  }
  const invalidCsrf = await request<unknown>(baseUrl, '/auth/bootstrap/complete', {
    method: 'POST',
    headers: {
      Cookie: login.auth.cookie,
      'X-CSRF-Token': 'wrong-csrf',
    },
    body: JSON.stringify(bootstrapPayload),
  })
  assert.equal(invalidCsrf.response.status, 403)

  const completed = await request<SessionData>(baseUrl, '/auth/bootstrap/complete', {
    method: 'POST',
    headers: {
      Cookie: login.auth.cookie,
      'X-CSRF-Token': login.auth.csrfToken,
    },
    body: JSON.stringify(bootstrapPayload),
  })
  assert.equal(completed.response.status, 200)
  assert.equal(completed.payload.data.requires_bootstrap_completion, false)
  assert.equal(completed.payload.data.email, bootstrapPayload.email)
  const replacementCookie = responseCookie(completed.response)
  assert.notEqual(replacementCookie, login.auth.cookie)

  const staleSession = await request<unknown>(baseUrl, '/auth/me', {
    headers: { Cookie: login.auth.cookie },
  })
  assert.equal(staleSession.response.status, 401)

  const refreshed = await request<CurrentUserData>(baseUrl, '/auth/me', {
    headers: { Cookie: replacementCookie },
  })
  assert.equal(refreshed.response.status, 200)
  assert.equal(refreshed.payload.data.display_name, bootstrapPayload.display_name)
  assert.equal(refreshed.payload.data.bootstrap_restricted, false)
  assert.equal(
    refreshed.payload.data.workspaces[0]?.organization_name,
    bootstrapPayload.organization_name,
  )
  assert.equal(
    refreshed.payload.data.workspaces[0]?.workspace_name,
    bootstrapPayload.workspace_name,
  )

  const business = await request<{ items: unknown[] }>(baseUrl, '/data-sources', {
    headers: {
      Cookie: replacementCookie,
      'X-Workspace-ID': refreshed.payload.data.workspaces[0]?.workspace_id ?? '',
    },
  })
  assert.equal(business.response.status, 200)
})

test('preview review transitions inject identity, enforce action permissions and preserve conflicts', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  const owner = await loginPreview(baseUrl)
  const reviewer = await loginPreview(baseUrl, previewReviewer)
  const dataManager = await loginPreview(baseUrl, previewDataManager)
  const queue = await businessRequest<ReviewItemPageData>(
    baseUrl,
    '/review-items',
    owner.auth,
  )
  const item = queue.payload.data.items[0]
  assert.ok(item)
  assert.equal(item.status, 'needs_review')

  const spoofedActor = await businessRequest<unknown>(
    baseUrl,
    `/review-items/${item.resource_type}/${item.resource_id}/transitions`,
    owner.auth,
    {
      method: 'POST',
      body: JSON.stringify({
        action: 'approve',
        expected_status: 'needs_review',
        actor_id: 'usr_spoofed',
      }),
    },
  )
  assert.equal(spoofedActor.response.status, 400)
  assert.equal(spoofedActor.payload.error?.code, 'VALIDATION_ERROR')

  const managerCannotReview = await businessRequest<unknown>(
    baseUrl,
    `/review-items/${item.resource_type}/${item.resource_id}/transitions`,
    dataManager.auth,
    {
      method: 'POST',
      body: JSON.stringify({
        action: 'approve',
        expected_status: 'needs_review',
      }),
    },
  )
  assert.equal(managerCannotReview.response.status, 403)
  assert.equal(managerCannotReview.payload.error?.code, 'HTTP_403')

  const reviewerCannotEdit = await businessRequest<unknown>(
    baseUrl,
    `/review-items/${item.resource_type}/${item.resource_id}/transitions`,
    reviewer.auth,
    {
      method: 'POST',
      body: JSON.stringify({
        action: 'withdraw',
        expected_status: 'needs_review',
      }),
    },
  )
  assert.equal(reviewerCannotEdit.response.status, 403)
  assert.equal(reviewerCannotEdit.payload.error?.code, 'HTTP_403')

  const missingNote = await businessRequest<unknown>(
    baseUrl,
    `/review-items/${item.resource_type}/${item.resource_id}/transitions`,
    reviewer.auth,
    {
      method: 'POST',
      body: JSON.stringify({
        action: 'reject',
        expected_status: 'needs_review',
      }),
    },
  )
  assert.equal(missingNote.response.status, 400)
  assert.equal(missingNote.payload.error?.code, 'REVIEW_NOTE_REQUIRED')

  const approved = await businessRequest<ReviewTransitionData>(
    baseUrl,
    `/review-items/${item.resource_type}/${item.resource_id}/transitions`,
    reviewer.auth,
    {
      method: 'POST',
      body: JSON.stringify({
        action: 'approve',
        expected_status: 'needs_review',
        note: '证据完整，审核通过',
      }),
    },
  )
  assert.equal(approved.response.status, 200)
  assert.deepEqual(approved.payload.data, {
    resource_type: item.resource_type,
    resource_id: item.resource_id,
    action: 'approve',
    from_status: 'needs_review',
    status: 'approved',
    allowed_actions: ['publish', 'withdraw'],
    audit_id: approved.payload.data.audit_id,
  })

  const stale = await businessRequest<unknown>(
    baseUrl,
    `/review-items/${item.resource_type}/${item.resource_id}/transitions`,
    owner.auth,
    {
      method: 'POST',
      body: JSON.stringify({
        action: 'publish',
        expected_status: 'needs_review',
      }),
    },
  )
  assert.equal(stale.response.status, 409)
  assert.equal(stale.payload.error?.code, 'REVIEW_STATUS_CONFLICT')

  const reviewerStillCannotEdit = await businessRequest<unknown>(
    baseUrl,
    `/review-items/${item.resource_type}/${item.resource_id}/transitions`,
    reviewer.auth,
    {
      method: 'POST',
      body: JSON.stringify({
        action: 'withdraw',
        expected_status: 'approved',
      }),
    },
  )
  assert.equal(reviewerStillCannotEdit.response.status, 403)

  const withdrawn = await businessRequest<ReviewTransitionData>(
    baseUrl,
    `/review-items/${item.resource_type}/${item.resource_id}/transitions`,
    dataManager.auth,
    {
      method: 'POST',
      body: JSON.stringify({
        action: 'withdraw',
        expected_status: 'approved',
      }),
    },
  )
  assert.equal(withdrawn.response.status, 200)
  assert.equal(withdrawn.payload.data.status, 'draft')
  assert.deepEqual(withdrawn.payload.data.allowed_actions, ['submit'])

  const audit = await businessRequest<AuditLogPageData>(
    baseUrl,
    `/audit-logs?resource_type=${item.resource_type}&resource_id=${encodeURIComponent(item.resource_id)}`,
    owner.auth,
  )
  assert.equal(audit.response.status, 200)
  const transitionAudit = audit.payload.data.items.find(
    (entry) => entry.audit_id === withdrawn.payload.data.audit_id,
  )
  assert.deepEqual(transitionAudit, {
    audit_id: withdrawn.payload.data.audit_id,
    actor_id: 'usr_preview_data_manager',
    action: 'review.withdraw',
    resource_type: item.resource_type,
    resource_id: item.resource_id,
    before_data: { status: 'approved' },
    after_data: { status: 'draft' },
    request_id: null,
    actor_type: 'user',
    created_at: transitionAudit?.created_at,
  })

  const invalidTransition = await businessRequest<unknown>(
    baseUrl,
    `/review-items/${item.resource_type}/${item.resource_id}/transitions`,
    reviewer.auth,
    {
      method: 'POST',
      body: JSON.stringify({
        action: 'approve',
        expected_status: 'draft',
      }),
    },
  )
  assert.equal(invalidTransition.response.status, 409)
  assert.equal(
    invalidTransition.payload.error?.code,
    'REVIEW_TRANSITION_CONFLICT',
  )

  const missing = await businessRequest<unknown>(
    baseUrl,
    '/review-items/skill/missing/transitions',
    owner.auth,
    {
      method: 'POST',
      body: JSON.stringify({
        action: 'submit',
        expected_status: 'draft',
      }),
    },
  )
  assert.equal(missing.response.status, 404)
  assert.equal(missing.payload.error?.code, 'REVIEW_ITEM_NOT_FOUND')
})

test('preview API keeps write, list, detail and child-item state aligned', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())
  const { auth } = await loginPreview(baseUrl)

  const dependencies = await request<{
    dependencies: Record<string, unknown>
  }>(baseUrl, '/health/dependencies')
  assert.deepEqual(Object.keys(dependencies.payload.data.dependencies).sort(), [
    'llm',
    'neo4j',
    'postgres',
    'vector_store',
  ])

  const source = await businessRequest<{ source_id: string }>(baseUrl, '/data-sources', auth, {
    method: 'POST',
    body: JSON.stringify({
      name: '契约联调源',
      source_type: 'job_board',
      trust_level: 'high',
    }),
  })
  assert.equal(source.response.status, 201)

  const created = await businessRequest<{
    task_id: string
    accepted_count: number
  }>(baseUrl, '/imports/job-postings', auth, {
    method: 'POST',
    body: JSON.stringify({
      source_id: source.payload.data.source_id,
      items: [
        {
          external_id: 'job_contract_001',
          title: 'AI Agent 工程师',
          raw_text: '负责 Agent 平台与工具调用。',
        },
      ],
    }),
  })
  assert.equal(created.response.status, 202)
  assert.equal(created.payload.data.accepted_count, 1)

  const taskId = created.payload.data.task_id
  const list = await businessRequest<{
    items: Array<{ task_id: string; failed_count: number }>
  }>(baseUrl, `/imports?source_id=${source.payload.data.source_id}`, auth)
  assert.equal(list.payload.data.items[0]?.task_id, taskId)
  assert.equal(list.payload.data.items[0]?.failed_count, 0)

  const detail = await businessRequest<{
    task_id: string
    status: string
    result: { created_count: number }
  }>(baseUrl, `/imports/${taskId}`, auth)
  assert.equal(detail.payload.data.task_id, taskId)
  assert.equal(detail.payload.data.status, 'succeeded')
  assert.equal(detail.payload.data.result.created_count, 1)

  const items = await businessRequest<{
    items: Array<{ external_id: string; status: string; error_code: string | null }>
  }>(baseUrl, `/imports/${taskId}/items`, auth)
  assert.equal(items.payload.data.items.length, 1)
  assert.equal(items.payload.data.items[0]?.external_id, 'job_contract_001')
  assert.equal(items.payload.data.items[0]?.status, 'succeeded')
  assert.equal(items.payload.data.items[0]?.error_code, null)

  const retry = await businessRequest<unknown>(baseUrl, `/imports/${taskId}/retry-failed`, auth, {
    method: 'POST',
  })
  assert.equal(retry.response.status, 409)
  assert.equal(retry.payload.error?.code, 'IMPORT_TASK_NOT_RERUNNABLE')

  const snapshot = await businessRequest<{ snapshot_id: string }>(baseUrl, '/graphs/snapshots', auth, {
    method: 'POST',
    body: JSON.stringify({ rebuild: false, label: '交付快照' }),
  })
  const exported = await businessRequest<{ label: string | null }>(
    baseUrl,
    `/graphs/snapshots/${snapshot.payload.data.snapshot_id}/export`,
    auth,
  )
  assert.equal(exported.payload.data.label, '交付快照')
})
