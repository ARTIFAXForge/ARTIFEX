import assert from 'node:assert/strict'
import { spawn, type ChildProcess } from 'node:child_process'
import { connect, createServer, type Socket } from 'node:net'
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
  reviewer_can_run_agent: boolean
}

type CurrentUserData = {
  auth_kind: 'session' | 'development'
  user_id: string
  email: string | null
  display_name: string
  avatar_url: string | null
  bootstrap_restricted: boolean
  workspaces: WorkspaceAccess[]
}

type UserAvatarData = {
  avatar_url: string
  content_type: 'image/jpeg' | 'image/png' | 'image/webp'
  size_bytes: number
  updated_at: string
}

type OrganizationListItem = {
  organization_id: string
  name: string
  slug: string
  role: 'owner' | 'admin' | 'member'
  can_create_workspace: boolean
  workspaces: Array<{
    workspace_id: string
    organization_id: string
    name: string
    slug: string
    reviewer_can_run_agent: boolean
    role: string | null
  }>
}

type AuthMethodsData = {
  methods: Array<{
    id: 'password' | 'feishu' | 'dingtalk' | 'wechat'
    type: 'local' | 'sso'
    display_name: string
  }>
}

type OrganizationCreatedData = {
  organization: {
    organization_id: string
    name: string
    workspaces: Array<{
      workspace_id: string
      name: string
      role: string | null
    }>
  }
}

type SSOAuthorizationData = {
  provider: 'feishu' | 'dingtalk' | 'wechat'
  operation: 'login' | 'bind'
  authorization_url: string
  expires_at: string
}

type SSOIdentityItem = {
  provider: 'feishu' | 'dingtalk' | 'wechat'
  display_name: string
  enabled: boolean
  bound: boolean
  identity: { display_name: string | null; bound_at: string } | null
}

type AuthContext = {
  cookie: string
  csrfToken: string
  workspaceId: string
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

async function startPreviewServer(
  envOverrides: Record<string, string> = {},
): Promise<{
  baseUrl: string
  child: ChildProcess
}> {
  const port = await reservePort()
  const child = spawn(process.execPath, ['mocks/server.mjs', String(port)], {
    cwd: process.cwd(),
    env: { ...process.env, ...envOverrides },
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
  if (
    init?.body &&
    !(typeof FormData !== 'undefined' && init.body instanceof FormData) &&
    !headers.has('content-type')
  ) {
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

type WebSocketFrame = Record<string, unknown> & { type?: string }

type AgentEventSocketProbe = {
  frames: WebSocketFrame[]
  waitFor: (
    predicate: (frame: WebSocketFrame) => boolean,
    timeoutMs?: number,
  ) => Promise<WebSocketFrame>
  close: () => void
}

function decodeServerWebSocketFrames(
  input: Buffer,
): { frames: WebSocketFrame[]; remainder: Buffer } {
  const frames: WebSocketFrame[] = []
  let offset = 0
  while (input.length - offset >= 2) {
    const first = input[offset] ?? 0
    const second = input[offset + 1] ?? 0
    let payloadLength = second & 0x7f
    let headerLength = 2
    if (payloadLength === 126) {
      if (input.length - offset < 4) break
      payloadLength = input.readUInt16BE(offset + 2)
      headerLength = 4
    } else if (payloadLength === 127) {
      if (input.length - offset < 10) break
      const length = input.readBigUInt64BE(offset + 2)
      assert.ok(length <= BigInt(Number.MAX_SAFE_INTEGER))
      payloadLength = Number(length)
      headerLength = 10
    }
    if (input.length - offset < headerLength + payloadLength) break
    const payload = input.subarray(
      offset + headerLength,
      offset + headerLength + payloadLength,
    )
    if ((first & 0x0f) === 0x1) {
      frames.push(JSON.parse(payload.toString('utf8')) as WebSocketFrame)
    }
    offset += headerLength + payloadLength
  }
  return { frames, remainder: input.subarray(offset) }
}

async function openAgentEventSocket(
  baseUrl: string,
  auth: AuthContext,
): Promise<AgentEventSocketProbe> {
  const apiUrl = new URL(baseUrl)
  const socket: Socket = connect({
    host: apiUrl.hostname,
    port: Number(apiUrl.port),
  })
  const frames: WebSocketFrame[] = []
  let buffer: Buffer = Buffer.alloc(0)
  let handshakeComplete = false
  let handshakeResolve: (() => void) | null = null
  let handshakeReject: ((error: Error) => void) | null = null
  const handshake = new Promise<void>((resolve, reject) => {
    handshakeResolve = resolve
    handshakeReject = reject
  })

  socket.on('connect', () => {
    const path = `/api/v1/agent/events?workspace_id=${encodeURIComponent(auth.workspaceId)}&after_sequence=0`
    socket.write([
      `GET ${path} HTTP/1.1`,
      `Host: ${apiUrl.hostname}:${apiUrl.port}`,
      'Upgrade: websocket',
      'Connection: Upgrade',
      'Sec-WebSocket-Version: 13',
      'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==',
      `Cookie: ${auth.cookie}`,
      '\r\n',
    ].join('\r\n'))
  })
  socket.on('data', (chunk) => {
    buffer = Buffer.concat([buffer, chunk])
    if (!handshakeComplete) {
      const headerEnd = buffer.indexOf('\r\n\r\n')
      if (headerEnd === -1) return
      const responseHead = buffer.subarray(0, headerEnd).toString('utf8')
      if (!responseHead.startsWith('HTTP/1.1 101')) {
        handshakeReject?.(new Error(`WebSocket upgrade failed: ${responseHead}`))
        socket.destroy()
        return
      }
      handshakeComplete = true
      buffer = buffer.subarray(headerEnd + 4)
      handshakeResolve?.()
    }
    const decoded = decodeServerWebSocketFrames(buffer)
    frames.push(...decoded.frames)
    buffer = decoded.remainder
  })
  socket.on('error', (error) => {
    if (!handshakeComplete) handshakeReject?.(error)
  })

  await Promise.race([
    handshake,
    delay(1_000).then(() => {
      throw new Error('Timed out opening Agent event socket')
    }),
  ])

  return {
    frames,
    async waitFor(predicate, timeoutMs = 1_000) {
      const deadline = Date.now() + timeoutMs
      while (Date.now() < deadline) {
        const frame = frames.find(predicate)
        if (frame) return frame
        await delay(10)
      }
      throw new Error('Timed out waiting for Agent WebSocket frame')
    },
    close() {
      socket.destroy()
    },
  }
}

test('preview auth uses a real cookie, restores the session, scopes workspaces and revokes logout', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  const methods = await request<AuthMethodsData>(baseUrl, '/auth/methods')
  assert.equal(methods.response.status, 200)
  assert.deepEqual(
    methods.payload.data.methods.map((method) => method.id),
    ['password', 'feishu', 'dingtalk', 'wechat'],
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
  assert.equal(recovered.payload.data.auth_kind, 'session')
  assert.equal(recovered.payload.data.email, previewOwner.email)
  assert.equal(recovered.payload.data.workspaces.length, 2)
  assert.equal(
    recovered.payload.data.workspaces[0]?.reviewer_can_run_agent,
    false,
  )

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

test('preview persists the account avatar and exposes it through current user', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())
  const { auth } = await loginPreview(baseUrl)
  const formData = new FormData()
  formData.append(
    'file',
    new Blob([new Uint8Array([137, 80, 78, 71])], { type: 'image/png' }),
    'avatar.png',
  )

  const uploaded = await request<UserAvatarData>(
    baseUrl,
    '/auth/me/avatar',
    authenticatedInit(auth, { method: 'PUT', body: formData }),
  )

  assert.equal(uploaded.response.status, 200)
  assert.equal(uploaded.payload.data.content_type, 'image/png')
  assert.match(uploaded.payload.data.avatar_url, /^\/api\/v1\/auth\/me\/avatar\?v=/)

  const me = await request<CurrentUserData>(
    baseUrl,
    '/auth/me',
    authenticatedInit(auth),
  )
  assert.equal(me.payload.data.avatar_url, uploaded.payload.data.avatar_url)

  const image = await fetch(`${baseUrl}/auth/me/avatar`, authenticatedInit(auth))
  assert.equal(image.status, 200)
  assert.equal(image.headers.get('content-type'), 'image/png')
  assert.deepEqual(new Uint8Array(await image.arrayBuffer()), new Uint8Array([137, 80, 78, 71]))

  const removed = await fetch(
    `${baseUrl}/auth/me/avatar`,
    authenticatedInit(auth, { method: 'DELETE' }),
  )
  assert.equal(removed.status, 204)
  const afterDelete = await request<CurrentUserData>(
    baseUrl,
    '/auth/me',
    authenticatedInit(auth),
  )
  assert.equal(afterDelete.payload.data.avatar_url, null)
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

test('preview login keeps the lockout after the failure window expires', async (context) => {
  const loginWindowMs = 2_000
  const loginLockoutMs = 6_000
  const { baseUrl, child } = await startPreviewServer({
    ARTIFEX_PREVIEW_LOGIN_WINDOW_MS: String(loginWindowMs),
    ARTIFEX_PREVIEW_LOGIN_LOCKOUT_MS: String(loginLockoutMs),
  })
  context.after(() => child.kill())

  for (let attempt = 1; attempt <= 6; attempt += 1) {
    const failed = await request<unknown>(baseUrl, '/auth/login', {
      method: 'POST',
      body: JSON.stringify({
        email: 'window-expired@example.com',
        password: `wrong-password-${attempt}`,
      }),
    })
    assert.equal(failed.response.status, attempt === 6 ? 429 : 401)
  }

  await delay(loginWindowMs + 100)
  const afterFailureWindow = await request<unknown>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify({
      email: 'window-expired@example.com',
      password: 'wrong-password-during-lockout',
    }),
  })
  assert.equal(afterFailureWindow.response.status, 429)
  assert.equal(afterFailureWindow.payload.error?.code, 'HTTP_429')

  const retryAfterSeconds = Number(afterFailureWindow.response.headers.get('retry-after'))
  assert.ok(Number.isInteger(retryAfterSeconds) && retryAfterSeconds > 0)
  await delay(retryAfterSeconds * 1_000 + 50)

  const afterLockout = await request<unknown>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify({
      email: 'window-expired@example.com',
      password: 'wrong-password-after-lockout',
    }),
  })
  assert.equal(afterLockout.response.status, 401)
})

test('preview successful logins do not exhaust the shared IP failure bucket', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  for (let attempt = 1; attempt <= 31; attempt += 1) {
    const login = await request<SessionData>(baseUrl, '/auth/login', {
      method: 'POST',
      body: JSON.stringify(previewOwner),
    })
    assert.equal(login.response.status, 200, `successful login ${attempt}`)
  }
})

test('preview successful login preserves shared IP failures and an active lock blocks valid credentials', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  for (let attempt = 1; attempt <= 29; attempt += 1) {
    const failed = await request<unknown>(baseUrl, '/auth/login', {
      method: 'POST',
      body: JSON.stringify({
        email: `shared-ip-failure-${attempt}@example.com`,
        password: `wrong-password-${attempt}`,
      }),
    })
    assert.equal(failed.response.status, 401, `shared IP failure ${attempt}`)
  }

  const successful = await request<SessionData>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify(previewOwner),
  })
  assert.equal(successful.response.status, 200)

  const thresholdFailure = await request<unknown>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify({
      email: 'shared-ip-threshold@example.com',
      password: 'wrong-password-at-threshold',
    }),
  })
  assert.equal(thresholdFailure.response.status, 401)

  const lockingFailure = await request<unknown>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify({
      email: 'shared-ip-locking@example.com',
      password: 'wrong-password-that-locks',
    }),
  })
  assert.equal(lockingFailure.response.status, 429)
  assert.equal(lockingFailure.payload.error?.code, 'HTTP_429')

  const validDuringLock = await request<SessionData>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify(previewOwner),
  })
  assert.equal(validDuringLock.response.status, 429)
  assert.equal(validDuringLock.payload.error?.code, 'HTTP_429')
})

test('preview exposes safe SSO authorization metadata and account binding state', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  const loginAuthorization = await request<SSOAuthorizationData>(
    baseUrl,
    '/auth/sso/wechat/authorize',
  )
  assert.equal(loginAuthorization.response.status, 200)
  assert.equal(loginAuthorization.payload.data.operation, 'login')
  assert.equal(
    new URL(loginAuthorization.payload.data.authorization_url).hostname,
    'open.weixin.qq.com',
  )
  assert.ok(Date.parse(loginAuthorization.payload.data.expires_at) > Date.now())

  const login = await loginPreview(baseUrl)
  const identities = await request<{ identities: SSOIdentityItem[] }>(
    baseUrl,
    '/users/me/sso-identities',
    { headers: { Cookie: login.auth.cookie } },
  )
  assert.equal(identities.response.status, 200)
  assert.equal(identities.payload.data.identities.length, 3)
  assert.equal(
    identities.payload.data.identities.find((item) => item.provider === 'feishu')
      ?.bound,
    true,
  )

  const missingCsrf = await request<unknown>(
    baseUrl,
    '/users/me/sso-identities/dingtalk/authorize',
    { method: 'POST', headers: { Cookie: login.auth.cookie } },
  )
  assert.equal(missingCsrf.response.status, 403)

  const binding = await request<SSOAuthorizationData>(
    baseUrl,
    '/users/me/sso-identities/dingtalk/authorize',
    {
      method: 'POST',
      headers: {
        Cookie: login.auth.cookie,
        'X-CSRF-Token': login.auth.csrfToken,
      },
    },
  )
  assert.equal(binding.response.status, 200)
  assert.equal(binding.payload.data.operation, 'bind')
  assert.equal(
    new URL(binding.payload.data.authorization_url).hostname,
    'login.dingtalk.com',
  )

  const unbound = await request<{ provider: string; removed: boolean }>(
    baseUrl,
    '/users/me/sso-identities/feishu',
    {
      method: 'DELETE',
      headers: {
        Cookie: login.auth.cookie,
        'X-CSRF-Token': login.auth.csrfToken,
      },
    },
  )
  assert.equal(unbound.response.status, 200)
  assert.equal(unbound.payload.data.removed, true)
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

test('preview lets an authenticated account create its first organization without a workspace header', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  const login = await request<SessionData>(baseUrl, '/auth/login', {
    method: 'POST',
    body: JSON.stringify(previewUnassigned),
  })
  const cookie = responseCookie(login.response)
  const created = await request<OrganizationCreatedData>(baseUrl, '/organizations', {
    method: 'POST',
    headers: {
      Cookie: cookie,
      'X-CSRF-Token': login.payload.data.csrf_token,
    },
    body: JSON.stringify({
      organization_name: '新组织',
      workspace_name: '岗位研究',
    }),
  })
  assert.equal(created.response.status, 201)
  assert.equal(created.payload.data.organization.name, '新组织')
  assert.equal(created.payload.data.organization.workspaces[0]?.role, 'owner')

  const me = await request<CurrentUserData>(baseUrl, '/auth/me', {
    headers: { Cookie: cookie },
  })
  assert.equal(me.response.status, 200)
  assert.equal(me.payload.data.workspaces[0]?.organization_name, '新组织')
  assert.equal(me.payload.data.workspaces[0]?.workspace_name, '岗位研究')
})

test('preview lists Organization permissions and creates another workspace idempotently', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  const owner = await loginPreview(baseUrl)
  const reviewer = await loginPreview(baseUrl, previewReviewer)
  const organizations = await request<OrganizationListItem[]>(
    baseUrl,
    '/organizations',
    { headers: { Cookie: owner.auth.cookie } },
  )
  assert.equal(organizations.response.status, 200)
  const organization = organizations.payload.data.find(
    (candidate) => candidate.organization_id === 'org_preview',
  )
  assert.equal(organization?.role, 'owner')
  assert.equal(organization?.can_create_workspace, true)
  assert.equal(organization?.workspaces.length, 2)

  const reviewerOrganizations = await request<OrganizationListItem[]>(
    baseUrl,
    '/organizations',
    { headers: { Cookie: reviewer.auth.cookie } },
  )
  assert.equal(reviewerOrganizations.payload.data[0]?.role, 'member')
  assert.equal(
    reviewerOrganizations.payload.data[0]?.can_create_workspace,
    false,
  )

  const missingKey = await businessRequest<unknown>(
    baseUrl,
    '/organizations/org_preview/workspaces',
    owner.auth,
    {
      method: 'POST',
      body: JSON.stringify({ name: '缺少幂等键' }),
    },
  )
  assert.equal(missingKey.response.status, 400)

  const forbidden = await businessRequest<unknown>(
    baseUrl,
    '/organizations/org_preview/workspaces',
    reviewer.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'workspace-create-forbidden' },
      body: JSON.stringify({ name: '无权创建' }),
    },
  )
  assert.equal(forbidden.response.status, 403)

  const createOptions = {
    method: 'POST',
    headers: { 'Idempotency-Key': 'workspace-create-1' },
    body: JSON.stringify({ name: '  校园招聘  ' }),
  }
  const created = await businessRequest<WorkspaceDetailData>(
    baseUrl,
    '/organizations/org_preview/workspaces',
    owner.auth,
    createOptions,
  )
  assert.equal(created.response.status, 201)
  assert.equal(created.payload.data.name, '校园招聘')
  assert.equal(created.payload.data.role, 'owner')

  const replay = await businessRequest<WorkspaceDetailData>(
    baseUrl,
    '/organizations/org_preview/workspaces',
    owner.auth,
    createOptions,
  )
  assert.equal(replay.response.status, 201)
  assert.equal(replay.payload.data.workspace_id, created.payload.data.workspace_id)

  const conflict = await businessRequest<unknown>(
    baseUrl,
    '/organizations/org_preview/workspaces',
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'workspace-create-1' },
      body: JSON.stringify({ name: '另一个名称' }),
    },
  )
  assert.equal(conflict.response.status, 409)

  const me = await request<CurrentUserData>(baseUrl, '/auth/me', {
    headers: { Cookie: owner.auth.cookie },
  })
  assert.ok(
    me.payload.data.workspaces.some(
      (workspace) => workspace.workspace_id === created.payload.data.workspace_id,
    ),
  )
})

test('preview accepts a one-time workspace invitation and establishes a session', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())
  const token = 'preview-invitation-token-0000000001'

  const invalid = await request<unknown>(baseUrl, '/auth/invitations/accept', {
    method: 'POST',
    body: JSON.stringify({ token: 'short', password: 'short', display_name: '' }),
  })
  assert.equal(invalid.response.status, 400)

  const accepted = await request<SessionData>(baseUrl, '/auth/invitations/accept', {
    method: 'POST',
    body: JSON.stringify({
      token,
      password: 'preview-invited-password',
      display_name: '受邀审核员',
    }),
  })
  assert.equal(accepted.response.status, 200)
  assert.equal(accepted.payload.data.email, 'invited.preview@example.com')

  const me = await request<CurrentUserData>(baseUrl, '/auth/me', {
    headers: { Cookie: responseCookie(accepted.response) },
  })
  assert.equal(me.response.status, 200)
  assert.equal(me.payload.data.workspaces[0]?.role, 'reviewer')

  const replay = await request<unknown>(baseUrl, '/auth/invitations/accept', {
    method: 'POST',
    body: JSON.stringify({
      token,
      password: 'preview-invited-password',
      display_name: '受邀审核员',
    }),
  })
  assert.equal(replay.response.status, 410)
})

test('preview lets an already authenticated account accept another workspace invitation', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())
  const login = await loginPreview(baseUrl, previewOwner)

  const accepted = await request<SessionData>(baseUrl, '/auth/invitations/accept', {
    method: 'POST',
    headers: { Cookie: login.auth.cookie },
    body: JSON.stringify({
      token: 'preview-existing-owner-invitation-token-0001',
      password: previewOwner.password,
      display_name: '预览管理员',
    }),
  })
  assert.equal(accepted.response.status, 200)
  assert.equal(accepted.payload.data.email, previewOwner.email)

  const me = await request<CurrentUserData>(baseUrl, '/auth/me', {
    headers: { Cookie: responseCookie(accepted.response) },
  })
  assert.equal(me.response.status, 200)
  assert.equal(
    me.payload.data.workspaces.some(
      (workspace) =>
        workspace.workspace_id === 'ws_preview_invited' &&
        workspace.role === 'analyst',
    ),
    true,
  )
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
  assert.deepEqual(Object.keys((dependencies.payload.data.dependencies.llm as { profiles: Record<string, unknown> }).profiles).sort(), [
    'agent',
    'job',
    'resume',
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
  const listedTask = list.payload.data.items.find((item) => item.task_id === taskId)
  assert.ok(listedTask)
  assert.equal(listedTask.failed_count, 0)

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
  const exported = await businessRequest<{
    label: string | null
    nodes: { element_id?: string; labels: string[] }[]
    edges: { source_element_id: string; target_element_id: string; rel_type: string }[]
    stats: Record<string, number>
  }>(
    baseUrl,
    `/graphs/snapshots/${snapshot.payload.data.snapshot_id}/export`,
    auth,
  )
  assert.equal(exported.payload.data.label, '交付快照')

  // 导出必须是可绘制的图：统计数字要和实际内容对得上，
  // 每条边的两个端点都要能在节点里找到，否则界面画不出关系。
  const { nodes, edges, stats } = exported.payload.data
  assert.ok(nodes.length > 0, '快照导出不能是空节点集')
  assert.ok(edges.length > 0, '快照导出不能是空关系集')
  assert.equal(stats.edge_count, edges.length)
  const countLabel = (label: string) =>
    nodes.filter((node) => node.labels.includes(label)).length
  assert.equal(stats.job_count, countLabel('Job'))
  assert.equal(stats.skill_count, countLabel('Skill'))
  assert.equal(stats.field_count, countLabel('Field'))
  assert.equal(stats.evidence_count, countLabel('Evidence'))
  assert.equal(stats.source_count, countLabel('Source'))
  assert.ok(
    stats.job_count >= 100,
    '本地快照需要至少 100 个岗位节点，才能覆盖百岗密度下的画布验收',
  )

  const elementIds = new Set(nodes.map((node) => node.element_id))
  assert.equal(elementIds.has(undefined), false, '每个节点都必须带 element_id')
  for (const edge of edges) {
    assert.ok(elementIds.has(edge.source_element_id), `关系起点悬空：${edge.rel_type}`)
    assert.ok(elementIds.has(edge.target_element_id), `关系终点悬空：${edge.rel_type}`)
  }
  // 必备与加分技能在图里是两种关系，合并成一种就丢掉了岗位定义的关键区分。
  const relTypes = new Set(edges.map((edge) => edge.rel_type))
  assert.ok(relTypes.has('REQUIRES'))
  assert.ok(relTypes.has('PREFERS'))
})

test('preview dashboard serves hourly availability and every visible panel', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())
  const { auth } = await loginPreview(baseUrl)
  const from = '2026-08-20T00:00:00.000Z'
  const to = '2026-08-27T00:00:00.000Z'

  const hourly = await businessRequest<{
    scope: { bucket: string }
    buckets: unknown[]
  }>(
    baseUrl,
    `/dashboard/dynamics?from=${from}&to=${to}&bucket=hour&timezone=Asia%2FShanghai`,
    auth,
  )
  assert.equal(hourly.response.status, 200)
  assert.equal(hourly.payload.data.scope.bucket, 'hour')
  assert.equal(hourly.payload.data.buckets.length, 168)

  const paths = [
    '/panorama/overview?top_n=5',
    '/panorama/jobs?page=1&page_size=6',
    '/dashboard/quality-summary',
    `/dashboard/role-growth?from=${from}&to=${to}&page=1&page_size=100`,
    `/dashboard/cleaning-validation?from=${from}&to=${to}`,
  ]
  for (const path of paths) {
    const result = await businessRequest<unknown>(baseUrl, path, auth)
    assert.equal(result.response.status, 200, path)
    assert.equal(result.payload.success, true, path)
  }
})

test('preview soft-deletes run histories and serves discovery records', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())
  const { auth } = await loginPreview(baseUrl)

  const before = await businessRequest<{
    items: Array<{ task_id: string }>
    total: number
  }>(baseUrl, '/imports', auth)
  assert.ok(before.payload.data.total > 0)
  const hiddenTaskId = before.payload.data.items[0]?.task_id
  assert.ok(hiddenTaskId)

  const cleared = await businessRequest<{
    deleted_count: number
    deleted_at: string
  }>(baseUrl, '/imports', auth, { method: 'DELETE' })
  assert.equal(cleared.response.status, 200)
  assert.equal(cleared.payload.data.deleted_count, before.payload.data.total)
  assert.ok(Number.isFinite(Date.parse(cleared.payload.data.deleted_at)))

  const after = await businessRequest<{ items: unknown[]; total: number }>(
    baseUrl,
    '/imports',
    auth,
  )
  assert.equal(after.payload.data.total, 0)
  assert.deepEqual(after.payload.data.items, [])

  const hiddenDetail = await businessRequest<unknown>(
    baseUrl,
    `/imports/${hiddenTaskId}`,
    auth,
  )
  assert.equal(hiddenDetail.response.status, 404)

  const extractionPage = await businessRequest<{
    items: Array<{
      extraction_id: string
      job_name: string
      source_name: string
      status: string
    }>
    total: number
  }>(baseUrl, '/extraction-runs?status=failed&keyword=%E7%A4%BA%E4%BE%8B', auth)
  assert.equal(extractionPage.response.status, 200)
  assert.equal(extractionPage.payload.data.total, 1)
  assert.equal(extractionPage.payload.data.items[0]?.status, 'failed')
  assert.match(extractionPage.payload.data.items[0]?.source_name ?? '', /示例/)

  const clearedExtractions = await businessRequest<{
    deleted_count: number
    deleted_at: string
  }>(baseUrl, '/extraction-runs', auth, { method: 'DELETE' })
  assert.equal(clearedExtractions.response.status, 200)
  assert.ok(clearedExtractions.payload.data.deleted_count > 0)

  const extractionAfter = await businessRequest<{ items: unknown[]; total: number }>(
    baseUrl,
    '/extraction-runs',
    auth,
  )
  assert.equal(extractionAfter.payload.data.total, 0)

  const discoveryPage = await businessRequest<{
    items: Array<{ candidate_id: string; job_title: string; status: string }>
    total: number
  }>(baseUrl, '/discovery-records?status=pending_review&keyword=AI', auth)
  assert.equal(discoveryPage.response.status, 200)
  assert.equal(discoveryPage.payload.data.total, 1)
  assert.equal(discoveryPage.payload.data.items[0]?.status, 'pending_review')
  assert.match(discoveryPage.payload.data.items[0]?.job_title ?? '', /AI/)

  const discoveryRunPage = await businessRequest<{
    items: Array<Record<string, unknown>>
    total: number
  }>(baseUrl, '/discovery-runs', auth)
  assert.equal(discoveryRunPage.response.status, 200)
  assert.ok(discoveryRunPage.payload.data.total > 0)
  const discoveryRun = discoveryRunPage.payload.data.items[0]
  assert.equal(typeof discoveryRun?.source_name, 'string')
  assert.equal(typeof discoveryRun?.duration_ms, 'number')
  assert.equal('run_id' in (discoveryRun ?? {}), false)
  assert.equal('source_id' in (discoveryRun ?? {}), false)
  assert.equal('job_id' in (discoveryRun ?? {}), false)
})

test('preview discovery source review defaults to zero and imports all server-side', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())
  const { auth } = await loginPreview(baseUrl)

  const list = await businessRequest<{
    items: Array<{
      task_id: string
      origin: string
      review_status: string
      accepted_count: number
      pending_count: number
      discovery_run_count: number
    }>
  }>(baseUrl, '/imports', auth)
  const batch = list.payload.data.items.find(
    (task) => task.origin === 'discovery' && task.review_status === 'pending',
  )
  assert.ok(batch)
  assert.equal(list.payload.data.items[0]?.task_id, batch.task_id)
  assert.equal(batch.accepted_count, 0)
  assert.equal(batch.pending_count, 3)
  assert.equal(batch.discovery_run_count, 2)

  const before = await businessRequest<{
    items: Array<{ item_id: number; status: string }>
  }>(baseUrl, `/imports/${batch.task_id}/items`, auth)
  assert.equal(before.payload.data.items.length, 3)
  assert.ok(
    before.payload.data.items.every((item) => item.status === 'pending_review'),
  )

  const reviewed = await businessRequest<{
    task_id: string
    import_task_id: string | null
    selected_count: number
    rejected_count: number
    pending_count: number
    review_status: string
  }>(baseUrl, `/imports/${batch.task_id}/review`, auth, {
    method: 'POST',
    body: JSON.stringify({
      decision: 'approve',
      selection_mode: 'all',
      selected_item_ids: [],
    }),
  })
  assert.equal(reviewed.response.status, 200)
  assert.equal(reviewed.payload.data.selected_count, 3)
  assert.equal(reviewed.payload.data.rejected_count, 0)
  assert.equal(reviewed.payload.data.pending_count, 0)
  assert.equal(reviewed.payload.data.import_task_id, batch.task_id)
  assert.equal(reviewed.payload.data.review_status, 'approved')

  const after = await businessRequest<{
    items: Array<{ item_id: number; status: string }>
  }>(baseUrl, `/imports/${batch.task_id}/items`, auth)
  assert.deepEqual(
    after.payload.data.items.map((item) => item.status),
    ['succeeded', 'succeeded', 'succeeded'],
  )
})

test('preview discovery review imports a selection and keeps the remainder pending', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())
  const { auth } = await loginPreview(baseUrl)

  const list = await businessRequest<{
    items: Array<{ task_id: string; origin: string; review_status: string }>
  }>(baseUrl, '/imports', auth)
  const batch = list.payload.data.items.find(
    (task) => task.origin === 'discovery' && task.review_status === 'pending',
  )
  assert.ok(batch)

  const before = await businessRequest<{
    items: Array<{ item_id: number; status: string }>
  }>(baseUrl, `/imports/${batch.task_id}/items`, auth)
  const selectedItemId = before.payload.data.items[0]?.item_id
  assert.equal(typeof selectedItemId, 'number')

  const reviewed = await businessRequest<{
    task_id: string
    import_task_id: string | null
    selected_count: number
    rejected_count: number
    pending_count: number
    review_status: string
  }>(baseUrl, `/imports/${batch.task_id}/review`, auth, {
    method: 'POST',
    body: JSON.stringify({
      decision: 'approve',
      selection_mode: 'selected',
      selected_item_ids: [selectedItemId],
    }),
  })

  assert.equal(reviewed.response.status, 200)
  assert.equal(reviewed.payload.data.task_id, batch.task_id)
  assert.notEqual(reviewed.payload.data.import_task_id, batch.task_id)
  assert.equal(reviewed.payload.data.selected_count, 1)
  assert.equal(reviewed.payload.data.rejected_count, 0)
  assert.equal(reviewed.payload.data.pending_count, 2)
  assert.equal(reviewed.payload.data.review_status, 'pending')

  const remaining = await businessRequest<{
    items: Array<{ item_id: number; status: string }>
  }>(baseUrl, `/imports/${batch.task_id}/items`, auth)
  assert.equal(remaining.payload.data.items.length, 2)
  assert.ok(
    remaining.payload.data.items.every((item) => item.status === 'pending_review'),
  )

  assert.ok(reviewed.payload.data.import_task_id)
  const imported = await businessRequest<{
    items: Array<{ item_id: number; status: string }>
  }>(baseUrl, `/imports/${reviewed.payload.data.import_task_id}/items`, auth)
  assert.deepEqual(
    imported.payload.data.items.map((item) => item.status),
    ['pending_review'],
  )

  const selectedTask = await businessRequest<{
    status: string
    review_status: string
  }>(baseUrl, `/imports/${reviewed.payload.data.import_task_id}`, auth)
  assert.equal(selectedTask.payload.data.status, 'pending')
  assert.equal(selectedTask.payload.data.review_status, 'preparing')

  const cancelled = await businessRequest<{
    requested_count: number
    cancelled_count: number
    cancelled_task_ids: string[]
  }>(baseUrl, '/imports/cancel', auth, {
    method: 'POST',
    body: JSON.stringify({
      task_ids: [reviewed.payload.data.import_task_id],
    }),
  })
  assert.equal(cancelled.response.status, 200)
  assert.equal(cancelled.payload.data.requested_count, 1)
  assert.equal(cancelled.payload.data.cancelled_count, 1)
  assert.deepEqual(cancelled.payload.data.cancelled_task_ids, [
    reviewed.payload.data.import_task_id,
  ])
})

test('preview job evidence quality is workspace scoped and preserves auditable evidence', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())
  const owner = await loginPreview(baseUrl)

  const report = await businessRequest<{
    job_id: string
    status: string
    scope: {
      document_count: number
      evaluated_document_count: number
      source_count: number
      evaluated_source_count: number
    }
    dimensions: {
      cross_source: { low_trust_only: boolean }
      noise: { missing_result_document_count: number }
      grounding: { semantic_verification: string }
    }
    claim_support: Array<{
      claim_id: string
      referenced_segment_ids: string[]
      valid_segment_ids: string[]
      supporting_source_groups: string[]
    }>
    evidence_excerpts: Array<{
      evidence_id: string
      segment_id: string
      raw_posting_id: string
      text_span: string
    }>
    sources: Array<{
      raw_posting_id: string
      source_id: string
      duplicate_classification: string
    }>
    policy: {
      max_comparison_characters: number
      reliable_trust_levels: string[]
      non_penalized_cleaning_warnings: string[]
      duplication_interpretation: string
    }
  }>(
    baseUrl,
    '/jobs/job_ai_application_engineer/evidence-quality',
    owner.auth,
  )

  assert.equal(report.response.status, 200)
  assert.equal(report.payload.data.job_id, 'job_ai_application_engineer')
  assert.equal(
    report.payload.data.dimensions.grounding.semantic_verification,
    'not_assessed',
  )
  assert.equal(
    report.payload.data.scope.evaluated_document_count,
    report.payload.data.scope.document_count,
  )
  assert.equal(
    report.payload.data.scope.evaluated_source_count,
    report.payload.data.scope.source_count,
  )
  assert.deepEqual(
    report.payload.data.policy.non_penalized_cleaning_warnings,
    ['html_markup_removed', 'markitdown_conversion'],
  )
  assert.deepEqual(report.payload.data.policy.reliable_trust_levels, ['medium', 'high'])
  assert.equal(report.payload.data.policy.max_comparison_characters, 20000)
  assert.equal(report.payload.data.dimensions.cross_source.low_trust_only, false)
  assert.equal(report.payload.data.dimensions.noise.missing_result_document_count, 0)
  assert.match(
    report.payload.data.policy.duplication_interpretation,
    /不会据此自动断言抄袭/,
  )
  assert.equal(report.payload.data.sources.length, 3)
  assert.equal(
    new Set(report.payload.data.sources.map((source) => source.raw_posting_id)).size,
    3,
  )
  assert.equal(
    report.payload.data.sources.filter(
      (source) => source.source_id === 'src_job_board_001',
    ).length,
    2,
  )
  const pythonClaim = report.payload.data.claim_support.find(
    (claim) => claim.claim_id === 'claim_skill_python',
  )
  assert.deepEqual(
    pythonClaim?.valid_segment_ids,
    ['seg_python_primary'],
  )
  assert.deepEqual(
    pythonClaim?.supporting_source_groups,
    ['group_preview_a', 'group_preview_b'],
  )
  assert.equal(
    report.payload.data.evidence_excerpts.some(
      (excerpt) => excerpt.segment_id === 'seg_python_peer',
    ),
    false,
  )

  const sandbox = await businessRequest<unknown>(
    baseUrl,
    '/jobs/job_ai_application_engineer/evidence-quality',
    { ...owner.auth, workspaceId: 'ws_preview_sandbox' },
  )
  assert.equal(sandbox.response.status, 404)
  assert.equal(sandbox.payload.error?.code, 'JOB_NOT_FOUND')

  const missing = await businessRequest<unknown>(
    baseUrl,
    '/jobs/job_missing/evidence-quality',
    owner.auth,
  )
  assert.equal(missing.response.status, 404)
  assert.equal(missing.payload.error?.code, 'JOB_NOT_FOUND')
})

test('preview resume single upload mirrors ResumeAccepted and validates settings and file errors', async (context) => {
  const { baseUrl, child } = await startPreviewServer({
    ARTIFEX_PREVIEW_RESUME_SETTLE_MS: '60000',
  })
  context.after(() => child.kill())
  const owner = await loginPreview(baseUrl)

  const formData = new FormData()
  formData.append(
    'file',
    new File(['Python\nFastAPI\nNeo4j'], '候选人简历.txt', {
      type: 'text/plain',
    }),
  )
  formData.append('settings', JSON.stringify({
    normalize_skills: true,
    hallucination_guard: true,
  }))

  const accepted = await businessRequest<{
    resume_id: string
    file_name: string
    parse_status: string
    parse_run_id: string
    run_no: number
  }>(baseUrl, '/resumes/parse', owner.auth, {
    method: 'POST',
    body: formData,
  })
  assert.equal(accepted.response.status, 202)
  assert.deepEqual(Object.keys(accepted.payload.data).sort(), [
    'file_name',
    'parse_run_id',
    'parse_status',
    'resume_id',
    'run_no',
  ])
  assert.equal(accepted.payload.data.file_name, '候选人简历.txt')
  assert.equal(accepted.payload.data.parse_status, 'pending')
  assert.match(accepted.payload.data.parse_run_id, /^rprun_/)
  assert.equal(accepted.payload.data.run_no, 1)

  const resumeId = accepted.payload.data.resume_id
  const running = await businessRequest<{
    parse_status: string
    candidate_profile: unknown
    latest_run: { retryable: boolean }
  }>(baseUrl, `/resumes/${encodeURIComponent(resumeId)}`, owner.auth)
  assert.equal(running.response.status, 200)
  assert.equal(running.payload.data.parse_status, 'running')
  assert.equal(running.payload.data.candidate_profile, null)
  assert.equal(running.payload.data.latest_run.retryable, false)

  const repeatedRead = await businessRequest<{
    parse_status: string
    candidate_profile: unknown
    latest_run: { retryable: boolean }
  }>(baseUrl, `/resumes/${encodeURIComponent(resumeId)}`, owner.auth)
  assert.equal(repeatedRead.payload.data.parse_status, 'running')
  assert.equal(repeatedRead.payload.data.candidate_profile, null)
  assert.equal(repeatedRead.payload.data.latest_run.retryable, false)

  const standaloneForm = new FormData()
  standaloneForm.append('file', new File(['FastAPI'], 'standalone-settings.txt'))
  standaloneForm.append('normalize_skills', 'false')
  standaloneForm.append('hallucination_guard', 'false')
  const standalone = await businessRequest<{
    resume_id: string
  }>(baseUrl, '/resumes/parse', owner.auth, {
    method: 'POST',
    body: standaloneForm,
  })
  assert.equal(standalone.response.status, 202)
  const standaloneDetail = await businessRequest<{
    latest_run: {
      normalize_skills: boolean
      hallucination_guard: boolean
    }
  }>(
    baseUrl,
    `/resumes/${encodeURIComponent(standalone.payload.data.resume_id)}`,
    owner.auth,
  )
  assert.equal(standaloneDetail.payload.data.latest_run.normalize_skills, false)
  assert.equal(standaloneDetail.payload.data.latest_run.hallucination_guard, false)

  const foreignWorkspace = await businessRequest<unknown>(
    baseUrl,
    `/resumes/${encodeURIComponent(resumeId)}`,
    { ...owner.auth, workspaceId: 'ws_preview_sandbox' },
  )
  assert.equal(foreignWorkspace.response.status, 404)
  assert.equal(foreignWorkspace.payload.error?.code, 'RESUME_NOT_FOUND')

  const deletion = await fetch(
    `${baseUrl}/resumes/${encodeURIComponent(resumeId)}`,
    authenticatedInit(owner.auth, { method: 'DELETE' }),
  )
  assert.equal(deletion.status, 204)
  assert.equal(await deletion.text(), '')

  const missing = await businessRequest<unknown>(
    baseUrl,
    `/resumes/${encodeURIComponent(resumeId)}`,
    owner.auth,
  )
  assert.equal(missing.response.status, 404)
  assert.equal(missing.payload.error?.code, 'RESUME_NOT_FOUND')

  const invalidSettings = [
    '{',
    '',
    'null',
    JSON.stringify({ unexpected: true }),
    JSON.stringify({ normalize_skills: 'true' }),
    JSON.stringify({ hallucination_guard: 1 }),
    JSON.stringify({ auto_confirm_threshold: 0 }),
    JSON.stringify({ auto_confirm_threshold: 1.01 }),
    JSON.stringify({ target_job_id: 'j'.repeat(201) }),
  ]
  for (const settings of invalidSettings) {
    const invalidForm = new FormData()
    invalidForm.append('file', new File(['resume'], 'invalid-settings.txt'))
    invalidForm.append('settings', settings)
    const invalid = await businessRequest<unknown>(
      baseUrl,
      '/resumes/parse',
      owner.auth,
      { method: 'POST', body: invalidForm },
    )
    assert.equal(invalid.response.status, 400)
    assert.equal(invalid.payload.error?.code, 'VALIDATION_ERROR')
    assert.equal(invalid.payload.error?.message, 'settings 必须是合法解析设置')
  }

  const invalidStandalone = new FormData()
  invalidStandalone.append('file', new File(['resume'], 'invalid-form-settings.txt'))
  invalidStandalone.append('normalize_skills', 'sometimes')
  const invalidStandaloneResult = await businessRequest<unknown>(
    baseUrl,
    '/resumes/parse',
    owner.auth,
    { method: 'POST', body: invalidStandalone },
  )
  assert.equal(invalidStandaloneResult.response.status, 400)
  assert.equal(invalidStandaloneResult.payload.error?.code, 'VALIDATION_ERROR')

  const singleFileErrors = [
    {
      file: new File([], 'empty.txt', { type: 'text/plain' }),
      status: 400,
      code: 'INVALID_RESUME_FILE',
    },
    {
      file: new File(['binary'], 'resume.exe', { type: 'application/octet-stream' }),
      status: 415,
      code: 'UNSUPPORTED_FILE_TYPE',
      message: '仅支持 PDF、DOCX、TXT、Markdown 和图片简历',
    },
    {
      file: new File(['not a pdf'], 'resume.pdf', { type: 'application/pdf' }),
      status: 415,
      code: 'UNSUPPORTED_FILE_TYPE',
      message: '仅支持 PDF、DOCX、TXT、Markdown 和图片简历',
    },
    {
      file: new File(['PKbroken'], 'resume.docx'),
      status: 400,
      code: 'INVALID_RESUME_FILE',
      message: 'DOCX 文件已损坏',
    },
    {
      file: new File(['not a zip'], 'resume.docx'),
      status: 415,
      code: 'UNSUPPORTED_FILE_TYPE',
      message: '仅支持 PDF、DOCX、TXT、Markdown 和图片简历',
    },
    {
      file: new File(['not a png'], 'resume.png'),
      status: 415,
      code: 'UNSUPPORTED_FILE_TYPE',
      message: '文件扩展名与图片内容不一致',
    },
    {
      file: new File([new Uint8Array([0xff, 0xfe, 0xfd])], 'resume.txt'),
      status: 400,
      code: 'INVALID_RESUME_FILE',
      message: '文本简历必须使用 UTF-8 编码',
    },
    {
      file: new File([new Uint8Array(10 * 1024 * 1024 + 1)], 'large.txt', {
        type: 'text/plain',
      }),
      status: 413,
      code: 'FILE_TOO_LARGE',
      message: '简历文件超过大小限制',
    },
  ]
  for (const expected of singleFileErrors) {
    const invalidForm = new FormData()
    invalidForm.append('file', expected.file)
    const invalid = await businessRequest<unknown>(
      baseUrl,
      '/resumes/parse',
      owner.auth,
      { method: 'POST', body: invalidForm },
    )
    assert.equal(invalid.response.status, expected.status)
    assert.equal(invalid.payload.error?.code, expected.code)
    if (expected.message) assert.equal(invalid.payload.error?.message, expected.message)
  }

  const validDocx = Buffer.from(
    'UEsDBBQAAAAAAHScH13HHBc8CAAAAAgAAAATAAAAW0NvbnRlbnRfVHlwZXNdLnhtbDxUeXBlcy8+UEsDBBQAAAAAAHScH11fW9FMCwAAAAsAAAARAAAAd29yZC9kb2N1bWVudC54bWw8ZG9jdW1lbnQvPlBLAQIUABQAAAAAAHScH13HHBc8CAAAAAgAAAATAAAAAAAAAAAAAACAAQAAAABbQ29udGVudF9UeXBlc10ueG1sUEsBAhQAFAAAAAAAdJwfXV9b0UwLAAAACwAAABEAAAAAAAAAAAAAAIABOQAAAHdvcmQvZG9jdW1lbnQueG1sUEsFBgAAAAACAAIAgAAAAHMAAAAAAA==',
    'base64',
  )
  const validDocxForm = new FormData()
  validDocxForm.append('file', new File([validDocx], 'valid.docx'))
  const validDocxResult = await businessRequest<unknown>(
    baseUrl,
    '/resumes/parse',
    owner.auth,
    { method: 'POST', body: validDocxForm },
  )
  assert.equal(validDocxResult.response.status, 202)

  const reviewer = await loginPreview(baseUrl, previewReviewer)
  const forbiddenForm = new FormData()
  forbiddenForm.append('file', new File(['resume'], 'reviewer.txt'))
  const forbidden = await businessRequest<unknown>(
    baseUrl,
    '/resumes/parse',
    reviewer.auth,
    { method: 'POST', body: forbiddenForm },
  )
  assert.equal(forbidden.response.status, 403)
  assert.equal(forbidden.payload.error?.code, 'HTTP_403')
})

test('preview resume batch receipt supports partial rejection and workbench aggregate semantics', async (context) => {
  const { baseUrl, child } = await startPreviewServer({
    ARTIFEX_PREVIEW_RESUME_SETTLE_MS: '60000',
  })
  context.after(() => child.kill())
  const owner = await loginPreview(baseUrl)

  const formData = new FormData()
  formData.append('files', new File(['Python'], 'accepted.txt', { type: 'text/plain' }))
  formData.append('files', new File([], 'empty.txt', { type: 'text/plain' }))
  formData.append('settings', JSON.stringify({
    normalize_skills: true,
    hallucination_guard: true,
  }))
  const receipt = await businessRequest<{
    accepted: number
    rejected: Array<{ file_name: string; reason: string }>
    items: Array<{
      id: string
      resume_id: string
      parse_run_id: string
      file_name: string
      status: string
      progress: number
      stage: string
      stage_label: string
      queue_position: number | null
    }>
  }>(baseUrl, '/resumes/parse', owner.auth, {
    method: 'POST',
    body: formData,
  })
  assert.equal(receipt.response.status, 202)
  assert.equal(receipt.payload.data.accepted, 1)
  assert.deepEqual(receipt.payload.data.rejected, [{
    file_name: 'empty.txt',
    reason: '简历文件不能为空',
  }])
  assert.equal(receipt.payload.data.items.length, 1)
  assert.deepEqual(Object.keys(receipt.payload.data.items[0] ?? {}).sort(), [
    'file_name',
    'id',
    'parse_run_id',
    'progress',
    'queue_position',
    'resume_id',
    'stage',
    'stage_label',
    'status',
  ])
  assert.equal(receipt.payload.data.items[0]?.id, receipt.payload.data.items[0]?.resume_id)
  assert.equal(receipt.payload.data.items[0]?.status, 'waiting')
  assert.equal(receipt.payload.data.items[0]?.progress, 0)
  assert.equal(receipt.payload.data.items[0]?.stage, 'queued')
  assert.equal(receipt.payload.data.items[0]?.stage_label, '等待解析')
  assert.equal(receipt.payload.data.items[0]?.queue_position, null)

  const initialStats = await businessRequest<{
    parsed_count: number
    imported_count: number
    success_rate: number | null
    avg_seconds: number | null
    snapshot_limit: number
    snapshot_truncated: boolean
  }>(baseUrl, '/resume-workbench/stats/today', owner.auth)
  assert.equal(initialStats.response.status, 200)
  assert.equal(initialStats.payload.data.parsed_count, 1)
  assert.equal(initialStats.payload.data.imported_count, 0)
  assert.equal(initialStats.payload.data.success_rate, null)
  assert.equal(initialStats.payload.data.avg_seconds, null)
  assert.equal(initialStats.payload.data.snapshot_limit, 500)
  assert.equal(initialStats.payload.data.snapshot_truncated, false)

  const firstQueue = await businessRequest<{
    items: Array<{
      resume_id: string
      candidate_name: string | null
      status: string
      queue_position: number | null
      skill_count: number
      review_status: string | null
      review_revision: number | null
    }>
    counts: { all: number; parsing: number; confirmed: number }
    total: number
    snapshot_limit: number
    snapshot_truncated: boolean
  }>(baseUrl, '/resume-workbench/queue?page=1&page_size=20', owner.auth)
  assert.equal(firstQueue.response.status, 200)
  assert.equal(firstQueue.payload.data.items[0]?.status, 'parsing')
  assert.equal(firstQueue.payload.data.items[0]?.candidate_name, 'accepted')
  assert.equal(firstQueue.payload.data.items[0]?.queue_position, null)
  assert.equal(firstQueue.payload.data.items[0]?.skill_count, 0)
  assert.equal(firstQueue.payload.data.items[0]?.review_status, 'pending')
  assert.equal(firstQueue.payload.data.items[0]?.review_revision, 0)
  assert.equal(firstQueue.payload.data.counts.all, 1)
  assert.equal(firstQueue.payload.data.counts.parsing, 1)
  assert.equal(firstQueue.payload.data.total, 1)
  assert.equal(firstQueue.payload.data.snapshot_limit, 500)
  assert.equal(firstQueue.payload.data.snapshot_truncated, false)

  const secondQueue = await businessRequest<{
    items: Array<{ status: string }>
    counts: { parsing: number; confirmed: number }
  }>(baseUrl, '/resume-workbench/queue?page=1&page_size=20', owner.auth)
  assert.equal(secondQueue.payload.data.items[0]?.status, 'parsing')
  assert.equal(secondQueue.payload.data.counts.parsing, 1)
  assert.equal(secondQueue.payload.data.counts.confirmed, 0)

  const resumeId = receipt.payload.data.items[0]?.resume_id
  assert.ok(resumeId)
  const byResumeId = await businessRequest<{
    items: Array<{ resume_id: string }>
    total: number
  }>(
    baseUrl,
    `/resume-workbench/queue?keyword=${encodeURIComponent(resumeId)}`,
    owner.auth,
  )
  assert.equal(byResumeId.payload.data.total, 1)
  assert.equal(byResumeId.payload.data.items[0]?.resume_id, resumeId)

  for (const path of [
    '/resume-workbench/queue?status=bogus',
    '/resume-workbench/queue?page=0',
    '/resume-workbench/queue?page_size=101',
    `/resume-workbench/queue?keyword=${'x'.repeat(201)}`,
  ]) {
    const invalidQueue = await businessRequest<unknown>(baseUrl, path, owner.auth)
    assert.equal(invalidQueue.response.status, 400)
    assert.equal(invalidQueue.payload.error?.code, 'VALIDATION_ERROR')
  }

  const invalidTimezone = await businessRequest<unknown>(
    baseUrl,
    '/resume-workbench/stats/today?timezone=No%2FSuch',
    owner.auth,
  )
  assert.equal(invalidTimezone.response.status, 400)
  assert.equal(invalidTimezone.payload.error?.code, 'INVALID_TIMEZONE')

  const tooMany = new FormData()
  for (let index = 0; index < 51; index += 1) {
    tooMany.append('files', new File(['x'], `resume-${index}.txt`))
  }
  const tooManyResult = await businessRequest<unknown>(
    baseUrl,
    '/resumes/parse',
    owner.auth,
    { method: 'POST', body: tooMany },
  )
  assert.equal(tooManyResult.response.status, 400)
  assert.equal(tooManyResult.payload.error?.code, 'TOO_MANY_FILES')

  const reviewer = await loginPreview(baseUrl, previewReviewer)
  const readableJobs = await businessRequest<{
    items: Array<{ id: string }>
  }>(baseUrl, '/resume-workbench/jobs?page=1&page_size=20', reviewer.auth)
  assert.equal(readableJobs.response.status, 200)
  assert.ok(readableJobs.payload.data.items.length > 0)
  const sandboxJobs = await businessRequest<{
    items: Array<{ id: string }>
  }>(
    baseUrl,
    '/resume-workbench/jobs?page=1&page_size=20',
    { ...owner.auth, workspaceId: 'ws_preview_sandbox' },
  )
  assert.equal(sandboxJobs.response.status, 200)
  assert.equal(sandboxJobs.payload.data.items.length, 0)
  for (const path of ['/resume-workbench/queue', '/resume-workbench/stats/today']) {
    const forbidden = await businessRequest<unknown>(baseUrl, path, reviewer.auth)
    assert.equal(forbidden.response.status, 403)
    assert.equal(forbidden.payload.error?.code, 'HTTP_403')
  }
})

test('preview resume lifecycle settles from elapsed time without read-triggered transitions', async (context) => {
  const { baseUrl, child } = await startPreviewServer({
    ARTIFEX_PREVIEW_RESUME_SETTLE_MS: '1',
  })
  context.after(() => child.kill())
  const owner = await loginPreview(baseUrl)

  const formData = new FormData()
  formData.append('file', new File(['Python'], 'clock-driven.txt'))
  const accepted = await businessRequest<{ resume_id: string }>(
    baseUrl,
    '/resumes/parse',
    owner.auth,
    { method: 'POST', body: formData },
  )
  assert.equal(accepted.response.status, 202)

  // No status endpoint is read until after the configured worker delay elapses.
  await delay(20)
  const succeeded = await businessRequest<{
    parse_status: string
    candidate_profile: { skills: Array<{ evidence_text: string }> }
    latest_run: { parse_run_id: string; retryable: boolean }
  }>(
    baseUrl,
    `/resumes/${encodeURIComponent(accepted.payload.data.resume_id)}`,
    owner.auth,
  )
  assert.equal(succeeded.payload.data.parse_status, 'succeeded')
  assert.equal(succeeded.payload.data.latest_run.retryable, false)
  assert.ok(succeeded.payload.data.candidate_profile.skills.length > 0)
  assert.ok(succeeded.payload.data.candidate_profile.skills[0]?.evidence_text)

  const completedQueue = await businessRequest<{
    items: Array<{ status: string }>
    counts: { confirmed: number }
  }>(baseUrl, '/resume-workbench/queue?page=1&page_size=20', owner.auth)
  assert.equal(completedQueue.payload.data.items[0]?.status, 'confirmed')
  assert.equal(completedQueue.payload.data.counts.confirmed, 1)

  const completedStats = await businessRequest<{
    parsed_count: number
    imported_count: number
    success_rate: number | null
    avg_seconds: number | null
    snapshot_limit: number
  }>(baseUrl, '/resume-workbench/stats/today', owner.auth)
  assert.equal(completedStats.payload.data.parsed_count, 1)
  assert.equal(completedStats.payload.data.imported_count, 1)
  assert.equal(completedStats.payload.data.success_rate, 1)
  assert.equal(completedStats.payload.data.avg_seconds, 4.2)
  assert.equal(completedStats.payload.data.snapshot_limit, 500)

  const talents = await businessRequest<{
    items: Array<{ id: string; name: string }>
    total: number
  }>(baseUrl, '/resume-workbench/talents?page=1&page_size=20', owner.auth)
  assert.equal(talents.payload.data.total, 1)
  assert.equal(talents.payload.data.items[0]?.id, accepted.payload.data.resume_id)

  const resumeId = accepted.payload.data.resume_id
  const profile = await businessRequest<{
    id: string
    status_label: string
    versions: Array<{ version: string; current: boolean }>
  }>(baseUrl, `/resume-workbench/talents/${encodeURIComponent(resumeId)}`, owner.auth)
  assert.equal(profile.payload.data.status_label, '已入库')
  assert.equal(profile.payload.data.versions[0]?.version, 'v1')
  assert.equal(profile.payload.data.versions[0]?.current, true)

  const edited = await businessRequest<{
    parse_run_id: string
    run_no: number
    version: string
    status: string
  }>(baseUrl, `/resumes/${encodeURIComponent(resumeId)}/versions`, owner.auth, {
    method: 'POST',
    body: JSON.stringify({
      candidate_name: '编辑后的候选人',
      work_experience_years: 2,
      education: [{
        source_index: 0,
        school: '示例大学',
        major: '计算机科学与技术',
        degree: '本科',
        start_date: null,
        end_date: null,
        description: null,
      }],
      work_experiences: [{
        source_index: null,
        company: '示例公司',
        title: '后端工程师',
        start_date: null,
        end_date: null,
        description: null,
      }],
      project_experiences: [{
        source_index: null,
        project_name: '知识图谱问答系统',
        role: null,
        start_date: null,
        end_date: null,
        description: null,
      }],
      skills: [{ name: 'Python', level: 'advanced' }],
      change_reason: '补充最新履历',
      expected_parse_run_id: succeeded.payload.data.latest_run.parse_run_id,
    }),
  })
  assert.equal(edited.response.status, 201)
  assert.equal(edited.payload.data.version, 'v2')
  assert.equal(edited.payload.data.status, 'confirmed')

  const versionOne = await businessRequest<{
    latest_run: { run_no: number }
  }>(baseUrl, `/resumes/${encodeURIComponent(resumeId)}/versions/1`, owner.auth)
  assert.equal(versionOne.payload.data.latest_run.run_no, 1)

  const restored = await businessRequest<{ version: string; status: string }>(
    baseUrl,
    `/resumes/${encodeURIComponent(resumeId)}/versions/1/restore`,
    owner.auth,
    { method: 'POST', body: JSON.stringify({ change_reason: '恢复初始解析内容' }) },
  )
  assert.equal(restored.response.status, 201)
  assert.equal(restored.payload.data.version, 'v3')
  assert.equal(restored.payload.data.status, 'confirmed')
})

test('preview resume aggregate snapshots report the fixed 500-record cap and truncation', async (context) => {
  const { baseUrl, child } = await startPreviewServer({
    ARTIFEX_PREVIEW_RESUME_SETTLE_MS: '60000',
  })
  context.after(() => child.kill())
  const owner = await loginPreview(baseUrl)

  let created = 0
  while (created < 501) {
    const upload = new FormData()
    const batchSize = Math.min(50, 501 - created)
    for (let offset = 0; offset < batchSize; offset += 1) {
      const index = created + offset
      upload.append('files', new File([`resume-${index}`], `resume-${index}.txt`))
    }
    const result = await businessRequest<{ accepted: number }>(
      baseUrl,
      '/resumes/parse',
      owner.auth,
      { method: 'POST', body: upload },
    )
    assert.equal(result.response.status, 202)
    assert.equal(result.payload.data.accepted, batchSize)
    created += batchSize
  }

  const queue = await businessRequest<{
    items: Array<{ id: string }>
    counts: { all: number; parsing: number }
    total: number
    has_next: boolean
    snapshot_limit: number
    snapshot_truncated: boolean
  }>(baseUrl, '/resume-workbench/queue?page=1&page_size=100', owner.auth)
  assert.equal(queue.response.status, 200)
  assert.equal(queue.payload.data.items.length, 100)
  assert.equal(queue.payload.data.counts.all, 500)
  assert.equal(queue.payload.data.counts.parsing, 500)
  assert.equal(queue.payload.data.total, 500)
  assert.equal(queue.payload.data.has_next, true)
  assert.equal(queue.payload.data.snapshot_limit, 500)
  assert.equal(queue.payload.data.snapshot_truncated, true)

  const stats = await businessRequest<{
    parsed_count: number
    imported_count: number
    success_rate: number | null
    snapshot_limit: number
    snapshot_truncated: boolean
  }>(baseUrl, '/resume-workbench/stats/today', owner.auth)
  assert.equal(stats.response.status, 200)
  assert.equal(stats.payload.data.parsed_count, 500)
  assert.equal(stats.payload.data.imported_count, 0)
  assert.equal(stats.payload.data.success_rate, null)
  assert.equal(stats.payload.data.snapshot_limit, 500)
  assert.equal(stats.payload.data.snapshot_truncated, true)
})

test('preview matching preserves evidence and returns one pain-point-first growth plan', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())
  const reviewer = await loginPreview(baseUrl, previewReviewer)

  const created = await businessRequest<{
    match_id: string
    target_job_id: string
    overall_score: number
    status: string
    recommendation_id: string | null
    learning_path_id: string | null
    matched_skills: Array<{ skill_id: string; candidate_evidence: string }>
    missing_skills: Array<{ skill_id: string; job_evidence_ids: string[] }>
  }>(baseUrl, '/matches', reviewer.auth, {
    method: 'POST',
    body: JSON.stringify({
      target_job_id: 'job_ai_application_engineer',
      candidate_name: '本地候选人',
      candidate_skills: [
        {
          skill_id: 'skill_python',
          skill_name: 'Python',
          source: 'project_experience',
          evidence: '在知识检索项目中实现 Python 服务',
        },
        {
          skill_name: 'RAG',
          source: 'work_experience',
          evidence: '负责企业知识库检索增强链路',
        },
      ],
      options: {
        include_recommendations: true,
        include_learning_path: true,
      },
    }),
  })
  assert.equal(created.response.status, 201)
  assert.equal(created.payload.data.status, 'succeeded')
  assert.ok(created.payload.data.overall_score > 0)
  assert.ok(created.payload.data.recommendation_id)
  assert.ok(created.payload.data.learning_path_id)
  assert.equal(
    created.payload.data.matched_skills.find((skill) => skill.skill_id === 'skill_python')?.candidate_evidence,
    '在知识检索项目中实现 Python 服务',
  )
  assert.ok(created.payload.data.missing_skills.every((skill) => Array.isArray(skill.job_evidence_ids)))

  const matchId = created.payload.data.match_id
  const list = await businessRequest<{
    items: Array<{ match_id: string; target_job_title: string | null }>
  }>(baseUrl, '/matches', reviewer.auth)
  assert.equal(list.response.status, 200)
  assert.equal(list.payload.data.items[0]?.match_id, matchId)
  assert.equal(list.payload.data.items[0]?.target_job_title, 'AI 应用工程师')

  const detail = await businessRequest<{
    match_id: string
    recommendation_id: string | null
    learning_path_id: string | null
  }>(baseUrl, `/matches/${encodeURIComponent(matchId)}`, reviewer.auth)
  assert.equal(detail.payload.data.match_id, matchId)
  assert.equal(detail.payload.data.recommendation_id, created.payload.data.recommendation_id)
  assert.equal(detail.payload.data.learning_path_id, created.payload.data.learning_path_id)

  const latestRecommendation = await businessRequest<{
    recommendation_id: string
    match_id: string
    items: Array<{
      evidence_ids: string[]
      learning_topics: string[]
      practice_tasks: string[]
      deliverable: string
      success_criteria: string[]
      evidence_to_collect: string[]
    }>
  }>(baseUrl, `/matches/${encodeURIComponent(matchId)}/recommendation`, reviewer.auth)
  assert.equal(latestRecommendation.payload.data.match_id, matchId)
  assert.ok(latestRecommendation.payload.data.items.every((item) => Array.isArray(item.evidence_ids)))
  assert.ok(latestRecommendation.payload.data.items.every((item) => item.learning_topics.length > 0))
  assert.ok(latestRecommendation.payload.data.items.every((item) => item.practice_tasks.length > 0))
  assert.ok(latestRecommendation.payload.data.items.every((item) => item.deliverable.length > 0))
  assert.ok(latestRecommendation.payload.data.items.every((item) => item.success_criteria.length > 0))
  assert.ok(latestRecommendation.payload.data.items.every((item) => item.evidence_to_collect.length > 0))
  assert.ok(latestRecommendation.payload.data.items.every((item) => !Object.hasOwn(item, 'estimated_hours')))
  assert.ok(latestRecommendation.payload.data.items.every((item) => !Object.hasOwn(item, 'suggested_actions')))

  const regeneratedRecommendation = await businessRequest<{
    generation: number
    items: unknown[]
  }>(baseUrl, '/recommendations', reviewer.auth, {
    method: 'POST',
    body: JSON.stringify({
      match_id: ` ${matchId} `,
      target_job_id: ` ${created.payload.data.target_job_id} `,
      max_items: 1,
    }),
  })
  assert.equal(regeneratedRecommendation.response.status, 201)
  assert.equal(regeneratedRecommendation.payload.data.generation, 2)
  assert.ok(regeneratedRecommendation.payload.data.items.length <= 1)

  const invalidRecommendationBodies: unknown[] = [
    null,
    [],
    {},
    { match_id: '   ' },
    { match_id: matchId, target_job_id: '   ' },
    { match_id: matchId, unexpected: true },
    { match_id: matchId, max_items: null },
    { match_id: matchId, max_items: 0 },
    { match_id: matchId, max_items: 21 },
    { match_id: matchId, max_items: 1.5 },
    { match_id: matchId, max_items: '5' },
  ]
  for (const invalidBody of invalidRecommendationBodies) {
    const invalid = await businessRequest<unknown>(baseUrl, '/recommendations', reviewer.auth, {
      method: 'POST',
      body: JSON.stringify(invalidBody),
    })
    assert.equal(invalid.response.status, 400)
    assert.equal(invalid.payload.error?.code, 'VALIDATION_ERROR')
  }

  const regeneratedPath = await businessRequest<{
    learning_path_id: string
    steps: Array<{
      learning_tasks: string[]
      practice_tasks: string[]
      deliverable: string
      checkpoints: string[]
      evidence_to_collect: string[]
    }>
  }>(baseUrl, '/learning-paths', reviewer.auth, {
    method: 'POST',
    body: JSON.stringify({
      match_id: matchId,
    }),
  })
  assert.equal(regeneratedPath.response.status, 201)
  assert.ok(regeneratedPath.payload.data.steps.every((step) => step.learning_tasks.length > 0))
  assert.ok(regeneratedPath.payload.data.steps.every((step) => step.practice_tasks.length > 0))
  assert.ok(regeneratedPath.payload.data.steps.every((step) => step.deliverable.length > 0))
  assert.ok(regeneratedPath.payload.data.steps.every((step) => step.checkpoints.length > 0))
  assert.ok(regeneratedPath.payload.data.steps.every((step) => step.evidence_to_collect.length > 0))
  assert.equal(Object.hasOwn(regeneratedPath.payload.data, 'total_hours'), false)
  assert.equal(Object.hasOwn(regeneratedPath.payload.data, 'total_weeks'), false)
  assert.equal(Object.hasOwn(regeneratedPath.payload.data, 'weekly_hours'), false)
  const restoredPath = await businessRequest<{
    learning_path_id: string
    steps: unknown[]
  }>(
    baseUrl,
    `/learning-paths/${encodeURIComponent(regeneratedPath.payload.data.learning_path_id)}`,
    reviewer.auth,
  )
  assert.equal(
    restoredPath.payload.data.learning_path_id,
    regeneratedPath.payload.data.learning_path_id,
  )
  assert.deepEqual(restoredPath.payload.data.steps, regeneratedPath.payload.data.steps)

  const invalidLearningPathBodies: unknown[] = [
    null,
    [],
    {},
    { match_id: '   ' },
    { match_id: matchId, target_job_id: '   ' },
    { match_id: matchId, unexpected: true },
    { match_id: matchId, time_budget_weeks: 8 },
    { match_id: matchId, weekly_hours: 10 },
  ]
  for (const invalidBody of invalidLearningPathBodies) {
    const invalid = await businessRequest<unknown>(baseUrl, '/learning-paths', reviewer.auth, {
      method: 'POST',
      body: JSON.stringify(invalidBody),
    })
    assert.equal(invalid.response.status, 400)
    assert.equal(invalid.payload.error?.code, 'VALIDATION_ERROR')
  }

  const mismatch = await businessRequest<unknown>(baseUrl, '/recommendations', reviewer.auth, {
    method: 'POST',
    body: JSON.stringify({ match_id: matchId, target_job_id: 'job_other' }),
  })
  assert.equal(mismatch.response.status, 409)
  assert.equal(mismatch.payload.error?.code, 'TARGET_JOB_MISMATCH')

  const pathMismatch = await businessRequest<unknown>(baseUrl, '/learning-paths', reviewer.auth, {
    method: 'POST',
    body: JSON.stringify({ match_id: matchId, target_job_id: 'job_other' }),
  })
  assert.equal(pathMismatch.response.status, 409)
  assert.equal(pathMismatch.payload.error?.code, 'TARGET_JOB_MISMATCH')
})

type WorkspaceDetailData = {
  workspace_id: string
  organization_id: string
  name: string
  slug: string
  reviewer_can_run_agent: boolean
  role: string | null
}

type WorkspaceMemberData = {
  user_id: string
  email: string
  display_name: string
  role: string
  joined_at: string
}

type InvitationIssuedData = {
  invitation_id: string
  email: string
  role: string
  token: string
  expires_at: string
}

type InvitationSummaryData = {
  email: string
  status: 'pending' | 'accepted' | 'expired' | 'revoked'
  send_count: number
}

type ApiKeyCreatedData = {
  api_key_id: string
  name: string
  token_prefix: string
  role: string
  expires_at: string | null
  revoked_at: string | null
  token: string
}

type ApiKeyData = Omit<ApiKeyCreatedData, 'token'>

test('preview workspace governance gates on role, issues one-time secrets and settles once', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  const owner = await loginPreview(baseUrl)
  const reviewer = await loginPreview(baseUrl, previewReviewer)
  const workspaceId = owner.auth.workspaceId

  const detail = await businessRequest<WorkspaceDetailData>(
    baseUrl,
    `/workspaces/${workspaceId}`,
    owner.auth,
  )
  assert.equal(detail.response.status, 200)
  assert.equal(detail.payload.data.role, 'owner')
  assert.equal(detail.payload.data.reviewer_can_run_agent, false)

  // reviewer holds catalog.review but not member.manage.
  const forbiddenMembers = await businessRequest<unknown>(
    baseUrl,
    `/workspaces/${reviewer.auth.workspaceId}/members`,
    reviewer.auth,
  )
  assert.equal(forbiddenMembers.response.status, 403)

  const renamed = await businessRequest<WorkspaceDetailData>(
    baseUrl,
    `/workspaces/${workspaceId}`,
    owner.auth,
    { method: 'PATCH', body: JSON.stringify({ name: '岗位研究（改名）' }) },
  )
  assert.equal(renamed.response.status, 200)
  assert.equal(renamed.payload.data.name, '岗位研究（改名）')

  const reviewerEnabled = await businessRequest<WorkspaceDetailData>(
    baseUrl,
    `/workspaces/${workspaceId}`,
    owner.auth,
    {
      method: 'PATCH',
      body: JSON.stringify({ reviewer_can_run_agent: true }),
    },
  )
  assert.equal(reviewerEnabled.response.status, 200)
  assert.equal(reviewerEnabled.payload.data.reviewer_can_run_agent, true)
  const reviewerMe = await request<CurrentUserData>(baseUrl, '/auth/me', {
    headers: { Cookie: reviewer.auth.cookie },
  })
  assert.equal(
    reviewerMe.payload.data.workspaces[0]?.reviewer_can_run_agent,
    true,
  )

  const rejectedUpdate = await businessRequest<unknown>(
    baseUrl,
    `/workspaces/${workspaceId}`,
    owner.auth,
    { method: 'PATCH', body: JSON.stringify({ name: '   ' }) },
  )
  assert.equal(rejectedUpdate.response.status, 400)

  const members = await businessRequest<WorkspaceMemberData[]>(
    baseUrl,
    `/workspaces/${workspaceId}/members`,
    owner.auth,
  )
  assert.equal(members.response.status, 200)
  const ownerRow = members.payload.data.find(
    (member) => member.user_id === owner.data.user_id,
  )
  assert.ok(ownerRow)
  assert.equal(ownerRow.role, 'owner')

  // The owner row can never be demoted through the member endpoint.
  const demoteOwner = await businessRequest<unknown>(
    baseUrl,
    `/workspaces/${workspaceId}/members/${owner.data.user_id}`,
    owner.auth,
    { method: 'PATCH', body: JSON.stringify({ role: 'viewer' }) },
  )
  assert.equal(demoteOwner.response.status, 409)

  const promoteToOwner = await businessRequest<unknown>(
    baseUrl,
    `/workspaces/${workspaceId}/members/${owner.data.user_id}`,
    owner.auth,
    { method: 'PATCH', body: JSON.stringify({ role: 'owner' }) },
  )
  assert.equal(promoteToOwner.response.status, 409)

  const seededInvitations = await businessRequest<InvitationSummaryData[]>(
    baseUrl,
    `/workspaces/${workspaceId}/invitations`,
    owner.auth,
  )
  assert.deepEqual(
    seededInvitations.payload.data.map(({ email, status, send_count }) => ({
      email,
      status,
      send_count,
    })),
    [
      { email: 'invited.preview@example.com', status: 'pending', send_count: 1 },
      { email: 'reviewer@example.com', status: 'accepted', send_count: 1 },
      { email: 'stale.preview@example.com', status: 'expired', send_count: 3 },
    ],
  )

  const invalidInvite = await businessRequest<unknown>(
    baseUrl,
    `/workspaces/${workspaceId}/invitations`,
    owner.auth,
    { method: 'POST', body: JSON.stringify({ email: 'nope', role: 'analyst' }) },
  )
  assert.equal(invalidInvite.response.status, 400)

  const ownerInviteRole = await businessRequest<unknown>(
    baseUrl,
    `/workspaces/${workspaceId}/invitations`,
    owner.auth,
    { method: 'POST', body: JSON.stringify({ email: 'new@example.com', role: 'owner' }) },
  )
  assert.equal(ownerInviteRole.response.status, 400)

  const invitation = await businessRequest<InvitationIssuedData>(
    baseUrl,
    `/workspaces/${workspaceId}/invitations`,
    owner.auth,
    { method: 'POST', body: JSON.stringify({ email: 'new@example.com', role: 'analyst' }) },
  )
  assert.equal(invitation.response.status, 201)
  assert.ok(invitation.payload.data.token.length > 0)
  assert.equal(invitation.payload.data.role, 'analyst')

  const adminKeyRole = await businessRequest<unknown>(
    baseUrl,
    `/workspaces/${workspaceId}/api-keys`,
    owner.auth,
    { method: 'POST', body: JSON.stringify({ name: '流水线', role: 'admin' }) },
  )
  assert.equal(adminKeyRole.response.status, 400)

  const createdKey = await businessRequest<ApiKeyCreatedData>(
    baseUrl,
    `/workspaces/${workspaceId}/api-keys`,
    owner.auth,
    { method: 'POST', body: JSON.stringify({ name: '导入流水线', role: 'data_manager' }) },
  )
  assert.equal(createdKey.response.status, 201)
  assert.ok(createdKey.payload.data.token.startsWith(createdKey.payload.data.token_prefix))

  const listedKeys = await businessRequest<ApiKeyData[]>(
    baseUrl,
    `/workspaces/${workspaceId}/api-keys`,
    owner.auth,
  )
  assert.equal(listedKeys.response.status, 200)
  const stored = listedKeys.payload.data.find(
    (key) => key.api_key_id === createdKey.payload.data.api_key_id,
  )
  assert.ok(stored)
  // The plaintext token is never readable again.
  assert.ok(!('token' in stored))

  // A 204 carries no body, so it is read with a raw fetch.
  const revoked = await fetch(
    `${baseUrl}/workspaces/${workspaceId}/api-keys/${createdKey.payload.data.api_key_id}`,
    authenticatedInit(owner.auth, { method: 'DELETE' }),
  )
  assert.equal(revoked.status, 204)
  assert.equal(await revoked.text(), '')

  const revokedTwice = await businessRequest<unknown>(
    baseUrl,
    `/workspaces/${workspaceId}/api-keys/${createdKey.payload.data.api_key_id}`,
    owner.auth,
    { method: 'DELETE' },
  )
  assert.equal(revokedTwice.response.status, 409)

  const selfTransfer = await businessRequest<unknown>(
    baseUrl,
    `/workspaces/${workspaceId}/transfer`,
    owner.auth,
    { method: 'POST', body: JSON.stringify({ target_user_id: owner.data.user_id }) },
  )
  assert.equal(selfTransfer.response.status, 409)

  const unknownTransfer = await businessRequest<unknown>(
    baseUrl,
    `/workspaces/${workspaceId}/transfer`,
    owner.auth,
    { method: 'POST', body: JSON.stringify({ target_user_id: 'usr_missing' }) },
  )
  assert.equal(unknownTransfer.response.status, 404)
})

type AgentReasoningEffort =
  | 'off'
  | 'minimal'
  | 'low'
  | 'medium'
  | 'high'
  | 'xhigh'
  | 'max'

type AgentConfigurationData = {
  model: string
  reasoning_effort: AgentReasoningEffort | null
  permission_mode: 'ask_me'
  approval_policy: 'always_ask'
}

type AgentModelOptionData = {
  id: string
  label: string
  supported_reasoning_efforts: AgentReasoningEffort[]
}

type AgentConfigurationCapabilitiesData = {
  default_configuration: AgentConfigurationData
  available_models: AgentModelOptionData[]
  permission_modes: ['ask_me']
  approval_policies: ['always_ask']
}

type AgentSessionConfigurationData = AgentConfigurationCapabilitiesData & {
  session_id: string
  revision: number
  configuration: AgentConfigurationData
  updated_at: string
}

type AgentSessionData = {
  session_id: string
  workspace_id: string
  created_by_actor_id: string
  title: string | null
  configuration: AgentConfigurationData | null
}

type AgentRunData = {
  run_id: string
  session_id: string
  workflow_name: string
  workflow_version: string
  purpose: string
  requested_mode: string
  effective_mode: string
  requested_reasoning_effort: AgentReasoningEffort | null
  effective_reasoning_effort: AgentReasoningEffort | null
  requested_model: string | null
  effective_model: string
  approval_policy: 'always_ask'
  status: string
  pending_input_id: string | null
  pending_input_version: number | null
  pending_action_id: string | null
  pending_action_version: number | null
  checkpoint_version: number | null
  command_sequence: number
  last_event_sequence: number
  budget_limits: { max_turns: number; max_llm_requests: number }
  terminal_reason: string | null
}

type AgentActionData = {
  action_id: string
  run_id: string
  action_version: number
  action_digest: string
  input_digest: string
  tool_name: string
  tool_version: string
  risk_level: number
  status: string
  summary: Record<string, unknown>
  current_decision_outcome: 'approve' | 'deny' | null
}

type AgentEventPageData = {
  items: Array<{
    event_id: string
    sequence: number
    event_type: string
    payload: Record<string, unknown>
  }>
  after_sequence: number
  next_after_sequence: number
  has_more: boolean
}

test('preview agent configuration persists per session and freezes each run', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  const owner = await loginPreview(baseUrl)
  const capabilities = await businessRequest<AgentConfigurationCapabilitiesData>(
    baseUrl,
    '/agent/configuration',
    owner.auth,
  )
  assert.equal(capabilities.response.status, 200)
  assert.equal(capabilities.payload.data.default_configuration.model, 'preview-agent-model')
  assert.deepEqual(capabilities.payload.data.permission_modes, ['ask_me'])
  assert.deepEqual(capabilities.payload.data.approval_policies, ['always_ask'])
  assert.ok(capabilities.payload.data.available_models.length >= 2)
  assert.ok(
    capabilities.payload.data.available_models.every(
      (model) => typeof model.id === 'string' && Array.isArray(model.supported_reasoning_efforts),
    ),
  )

  const readiness = await businessRequest<{
    accepts_runs: boolean
    missing_components: string[]
  }>(baseUrl, '/agent/operations/readiness', owner.auth)
  assert.equal(readiness.response.status, 200)
  assert.equal(readiness.payload.data.accepts_runs, true)
  assert.deepEqual(readiness.payload.data.missing_components, [])

  const initialConfiguration: AgentConfigurationData = {
    model: 'preview-agent-fast',
    reasoning_effort: 'low',
    permission_mode: 'ask_me',
    approval_policy: 'always_ask',
  }
  const session = await businessRequest<AgentSessionData>(
    baseUrl,
    '/agent/sessions',
    owner.auth,
    {
      method: 'POST',
      body: JSON.stringify({
        title: '配置固化验证',
        configuration: initialConfiguration,
      }),
    },
  )
  assert.equal(session.response.status, 201)
  assert.deepEqual(session.payload.data.configuration, initialConfiguration)

  const sessionId = session.payload.data.session_id
  const stored = await businessRequest<AgentSessionConfigurationData>(
    baseUrl,
    `/agent/sessions/${sessionId}/configuration`,
    owner.auth,
  )
  assert.equal(stored.response.status, 200)
  assert.equal(stored.payload.data.revision, 1)
  assert.deepEqual(stored.payload.data.configuration, initialConfiguration)
  assert.equal(stored.payload.data.default_configuration.model, 'preview-agent-model')
  assert.equal(stored.payload.data.available_models[0]?.id, 'preview-agent-model')

  const updated = await businessRequest<AgentSessionConfigurationData>(
    baseUrl,
    `/agent/sessions/${sessionId}/configuration`,
    owner.auth,
    {
      method: 'PATCH',
      body: JSON.stringify({
        expected_revision: 1,
        configuration: { reasoning_effort: 'medium' },
      }),
    },
  )
  assert.equal(updated.response.status, 200)
  assert.equal(updated.payload.data.revision, 2)
  assert.deepEqual(updated.payload.data.configuration, {
    ...initialConfiguration,
    reasoning_effort: 'medium',
  })

  const unchanged = await businessRequest<AgentSessionConfigurationData>(
    baseUrl,
    `/agent/sessions/${sessionId}/configuration`,
    owner.auth,
    {
      method: 'PATCH',
      body: JSON.stringify({
        expected_revision: 1,
        configuration: { reasoning_effort: 'medium' },
      }),
    },
  )
  assert.equal(unchanged.response.status, 200)
  assert.equal(unchanged.payload.data.revision, 2)
  assert.equal(unchanged.payload.data.updated_at, updated.payload.data.updated_at)

  const staleUpdate = await businessRequest<unknown>(
    baseUrl,
    `/agent/sessions/${sessionId}/configuration`,
    owner.auth,
    {
      method: 'PATCH',
      body: JSON.stringify({
        expected_revision: 1,
        configuration: { model: 'preview-agent-model' },
      }),
    },
  )
  assert.equal(staleUpdate.response.status, 409)
  assert.equal(
    staleUpdate.payload.error?.code,
    'AGENT_CONFIGURATION_REVISION_CONFLICT',
  )

  const runBody = {
    workflow_name: 'job_research',
    workflow_version: '1',
    purpose: '验证会话配置继承',
    mode: 'ask_me',
    user_message: '验证会话配置继承',
  }
  const firstRun = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-config-run-1' },
      body: JSON.stringify(runBody),
    },
  )
  assert.equal(firstRun.response.status, 202)
  assert.equal(firstRun.payload.data.requested_model, null)
  assert.equal(firstRun.payload.data.effective_model, 'preview-agent-fast')
  assert.equal(firstRun.payload.data.requested_reasoning_effort, null)
  assert.equal(firstRun.payload.data.effective_reasoning_effort, 'medium')
  assert.equal(firstRun.payload.data.approval_policy, 'always_ask')

  const sessions = await businessRequest<{
    items: Array<{
      session_id: string
      run_count: number
      active_run_count: number
      latest_run: { run_id: string } | null
    }>
    next_cursor: string | null
    has_more: boolean
  }>(baseUrl, '/agent/sessions?limit=30', owner.auth)
  assert.equal(sessions.response.status, 200)
  assert.equal(sessions.payload.data.items[0]?.session_id, sessionId)
  assert.equal(sessions.payload.data.items[0]?.run_count, 1)
  assert.equal(sessions.payload.data.items[0]?.active_run_count, 1)
  assert.equal(sessions.payload.data.items[0]?.latest_run?.run_id, firstRun.payload.data.run_id)

  const blockedWhileActive = await businessRequest<unknown>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-config-active-conflict' },
      body: JSON.stringify(runBody),
    },
  )
  assert.equal(blockedWhileActive.response.status, 409)
  assert.equal(blockedWhileActive.payload.error?.code, 'AGENT_RUN_STATE_CONFLICT')

  const cancelledFirst = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${firstRun.payload.data.run_id}/cancel`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-config-cancel-1' },
      body: JSON.stringify({}),
    },
  )
  assert.equal(cancelledFirst.response.status, 202)
  assert.equal(cancelledFirst.payload.data.status, 'cancelled')

  const reconfigured = await businessRequest<AgentSessionConfigurationData>(
    baseUrl,
    `/agent/sessions/${sessionId}/configuration`,
    owner.auth,
    {
      method: 'PATCH',
      body: JSON.stringify({
        expected_revision: 2,
        configuration: {
          model: 'preview-agent-model',
          reasoning_effort: 'high',
        },
      }),
    },
  )
  assert.equal(reconfigured.response.status, 200)
  assert.equal(reconfigured.payload.data.revision, 3)
  assert.equal(reconfigured.payload.data.configuration.model, 'preview-agent-model')
  assert.equal(reconfigured.payload.data.configuration.reasoning_effort, 'high')

  const frozenFirst = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${firstRun.payload.data.run_id}`,
    owner.auth,
  )
  assert.equal(frozenFirst.payload.data.effective_model, 'preview-agent-fast')
  assert.equal(frozenFirst.payload.data.effective_reasoning_effort, 'medium')

  const secondRun = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-config-run-2' },
      body: JSON.stringify({
        ...runBody,
        purpose: '验证单次运行覆盖',
        user_message: '验证单次运行覆盖',
        model: 'preview-agent-fast',
        reasoning_effort: 'minimal',
        approval_policy: 'always_ask',
      }),
    },
  )
  assert.equal(secondRun.response.status, 202)
  assert.notEqual(secondRun.payload.data.run_id, firstRun.payload.data.run_id)
  assert.equal(secondRun.payload.data.requested_model, 'preview-agent-fast')
  assert.equal(secondRun.payload.data.effective_model, 'preview-agent-fast')
  assert.equal(secondRun.payload.data.requested_reasoning_effort, 'minimal')
  assert.equal(secondRun.payload.data.effective_reasoning_effort, 'minimal')
  assert.equal(secondRun.payload.data.approval_policy, 'always_ask')

  await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${secondRun.payload.data.run_id}/cancel`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-config-cancel-2' },
      body: JSON.stringify({}),
    },
  )
  const sameTextNewTurn = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-config-run-3' },
      body: JSON.stringify({
        ...runBody,
        purpose: '验证单次运行覆盖',
        user_message: '验证单次运行覆盖',
        model: 'preview-agent-fast',
        reasoning_effort: 'minimal',
        approval_policy: 'always_ask',
      }),
    },
  )
  assert.equal(sameTextNewTurn.response.status, 202)
  assert.notEqual(sameTextNewTurn.payload.data.run_id, secondRun.payload.data.run_id)
  assert.equal(sameTextNewTurn.payload.data.session_id, sessionId)
})

test('preview agent resources and event streams remain private to their creating actor', async (context) => {
  const { baseUrl, child } = await startPreviewServer({
    ARTIFEX_PREVIEW_AGENT_AUTOPLAY: '1',
    ARTIFEX_PREVIEW_AGENT_ACTIONS: '1',
  })
  context.after(() => child.kill())

  const owner = await loginPreview(baseUrl)
  const dataManager = await loginPreview(baseUrl, previewDataManager)
  assert.equal(dataManager.auth.workspaceId, owner.auth.workspaceId)

  const ownerSocket = await openAgentEventSocket(baseUrl, owner.auth)
  context.after(() => ownerSocket.close())
  await ownerSocket.waitFor((frame) => frame.type === 'connection.ready')
  const foreignSocket = await openAgentEventSocket(baseUrl, dataManager.auth)
  context.after(() => foreignSocket.close())
  await foreignSocket.waitFor((frame) => frame.type === 'connection.ready')

  const session = await businessRequest<AgentSessionData>(
    baseUrl,
    '/agent/sessions',
    owner.auth,
    {
      method: 'POST',
      body: JSON.stringify({ title: 'Actor 隔离验证' }),
    },
  )
  assert.equal(session.response.status, 201)
  const sessionId = session.payload.data.session_id
  const runBody = {
    workflow_name: 'job_research',
    workflow_version: '1',
    purpose: '验证同 Workspace 的 Agent 资源不会跨账号泄漏',
    mode: 'ask_me',
    user_message: '验证 Agent actor 隔离',
  }
  const created = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-actor-private-owner-run' },
      body: JSON.stringify(runBody),
    },
  )
  assert.equal(created.response.status, 202)
  const runId = created.payload.data.run_id

  let waitingInput = created
  for (let attempt = 0; attempt < 50; attempt += 1) {
    waitingInput = await businessRequest<AgentRunData>(
      baseUrl,
      `/agent/runs/${runId}`,
      owner.auth,
    )
    if (waitingInput.payload.data.status === 'waiting_input') break
    await delay(50)
  }
  assert.equal(waitingInput.payload.data.status, 'waiting_input')
  await ownerSocket.waitFor((frame) => {
    if (frame.type !== 'agent.event' ||
      typeof frame.event !== 'object' || frame.event === null) return false
    return (frame.event as { run_id?: string }).run_id === runId
  })

  const foreignSessions = await businessRequest<{
    items: Array<{ session_id: string }>
  }>(baseUrl, '/agent/sessions?limit=100', dataManager.auth)
  assert.equal(foreignSessions.response.status, 200)
  assert.ok(!foreignSessions.payload.data.items.some((item) => item.session_id === sessionId))

  const foreignConfiguration = await businessRequest<unknown>(
    baseUrl,
    `/agent/sessions/${sessionId}/configuration`,
    dataManager.auth,
  )
  assert.equal(foreignConfiguration.response.status, 404)
  assert.equal(foreignConfiguration.payload.error?.code, 'AGENT_SESSION_NOT_FOUND')
  const foreignConfigurationUpdate = await businessRequest<unknown>(
    baseUrl,
    `/agent/sessions/${sessionId}/configuration`,
    dataManager.auth,
    {
      method: 'PATCH',
      body: JSON.stringify({
        expected_revision: 0,
        configuration: { reasoning_effort: 'low' },
      }),
    },
  )
  assert.equal(foreignConfigurationUpdate.response.status, 404)
  assert.equal(foreignConfigurationUpdate.payload.error?.code, 'AGENT_SESSION_NOT_FOUND')

  const foreignRunCreate = await businessRequest<unknown>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    dataManager.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-actor-private-foreign-run' },
      body: JSON.stringify(runBody),
    },
  )
  assert.equal(foreignRunCreate.response.status, 404)
  assert.equal(foreignRunCreate.payload.error?.code, 'AGENT_SESSION_NOT_FOUND')

  const foreignMessages = await businessRequest<unknown>(
    baseUrl,
    `/agent/sessions/${sessionId}/messages`,
    dataManager.auth,
  )
  assert.equal(foreignMessages.response.status, 404)
  assert.equal(foreignMessages.payload.error?.code, 'AGENT_SESSION_NOT_FOUND')

  for (const path of [
    `/agent/runs/${runId}`,
    `/agent/runs/${runId}/events`,
  ]) {
    const response = await businessRequest<unknown>(baseUrl, path, dataManager.auth)
    assert.equal(response.response.status, 404)
    assert.equal(response.payload.error?.code, 'AGENT_RUN_NOT_FOUND')
  }

  const foreignAnswer = await businessRequest<unknown>(
    baseUrl,
    `/agent/runs/${runId}/messages`,
    dataManager.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-actor-private-foreign-answer' },
      body: JSON.stringify({
        pending_input_id: waitingInput.payload.data.pending_input_id,
        pending_input_version: waitingInput.payload.data.pending_input_version,
        expected_checkpoint_version: waitingInput.payload.data.checkpoint_version,
        answers: { scope: '仅当前岗位', evidence_threshold: '0.8' },
      }),
    },
  )
  assert.equal(foreignAnswer.response.status, 404)
  assert.equal(foreignAnswer.payload.error?.code, 'AGENT_RUN_NOT_FOUND')

  const foreignControl = await businessRequest<unknown>(
    baseUrl,
    `/agent/runs/${runId}/pause`,
    dataManager.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-actor-private-foreign-pause' },
      body: JSON.stringify({}),
    },
  )
  assert.equal(foreignControl.response.status, 404)
  assert.equal(foreignControl.payload.error?.code, 'AGENT_RUN_NOT_FOUND')

  const foreignEvents = await businessRequest<{
    items: Array<{ run_id: string }>
    next_after_sequence: number
    head_sequence: number
  }>(baseUrl, '/agent/events?after_sequence=0&limit=200', dataManager.auth)
  assert.equal(foreignEvents.response.status, 200)
  assert.deepEqual(foreignEvents.payload.data.items, [])
  assert.ok(foreignEvents.payload.data.head_sequence > 0)
  assert.equal(
    foreignEvents.payload.data.next_after_sequence,
    foreignEvents.payload.data.head_sequence,
  )
  const ownerEvents = await businessRequest<{
    items: Array<{ run_id: string }>
  }>(baseUrl, '/agent/events?after_sequence=0&limit=200', owner.auth)
  assert.ok(ownerEvents.payload.data.items.some((item) => item.run_id === runId))
  assert.ok(!foreignSocket.frames.some((frame) => frame.type === 'agent.event'))

  const answered = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${runId}/messages`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-actor-private-owner-answer' },
      body: JSON.stringify({
        pending_input_id: waitingInput.payload.data.pending_input_id,
        pending_input_version: waitingInput.payload.data.pending_input_version,
        expected_checkpoint_version: waitingInput.payload.data.checkpoint_version,
        answers: { scope: '仅当前岗位', evidence_threshold: '0.8' },
      }),
    },
  )
  assert.equal(answered.response.status, 202)

  let waitingDecision = answered
  for (let attempt = 0; attempt < 40; attempt += 1) {
    waitingDecision = await businessRequest<AgentRunData>(
      baseUrl,
      `/agent/runs/${runId}`,
      owner.auth,
    )
    if (waitingDecision.payload.data.status === 'waiting_decision') break
    await delay(50)
  }
  assert.equal(waitingDecision.payload.data.status, 'waiting_decision')
  const actionId = waitingDecision.payload.data.pending_action_id
  assert.ok(actionId)
  const ownerAction = await businessRequest<AgentActionData>(
    baseUrl,
    `/agent/actions/${actionId}`,
    owner.auth,
  )
  assert.equal(ownerAction.response.status, 200)

  const foreignAction = await businessRequest<unknown>(
    baseUrl,
    `/agent/actions/${actionId}`,
    dataManager.auth,
  )
  assert.equal(foreignAction.response.status, 404)
  assert.equal(foreignAction.payload.error?.code, 'AGENT_ACTION_NOT_FOUND')
  const decisionBody = {
    outcome: 'approve',
    expected_action_digest: ownerAction.payload.data.action_digest,
    expected_action_version: ownerAction.payload.data.action_version,
  }
  const foreignDecision = await businessRequest<unknown>(
    baseUrl,
    `/agent/actions/${actionId}/decision`,
    dataManager.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-actor-private-foreign-decision' },
      body: JSON.stringify(decisionBody),
    },
  )
  assert.equal(foreignDecision.response.status, 404)
  assert.equal(foreignDecision.payload.error?.code, 'AGENT_ACTION_NOT_FOUND')

  const approved = await businessRequest<AgentActionData>(
    baseUrl,
    `/agent/actions/${actionId}/decision`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-actor-private-owner-decision' },
      body: JSON.stringify(decisionBody),
    },
  )
  assert.equal(approved.response.status, 202)

  let completed = waitingDecision
  for (let attempt = 0; attempt < 50; attempt += 1) {
    completed = await businessRequest<AgentRunData>(
      baseUrl,
      `/agent/runs/${runId}`,
      owner.auth,
    )
    if (completed.payload.data.status === 'completed') break
    await delay(50)
  }
  assert.equal(completed.payload.data.status, 'completed')
  await delay(50)
  assert.ok(!foreignSocket.frames.some((frame) => frame.type === 'agent.event'))

  const foreignEventsAfterCompletion = await businessRequest<{
    items: Array<{ run_id: string }>
    next_after_sequence: number
    head_sequence: number
  }>(baseUrl, '/agent/events?after_sequence=0&limit=200', dataManager.auth)
  assert.deepEqual(foreignEventsAfterCompletion.payload.data.items, [])
  assert.equal(
    foreignEventsAfterCompletion.payload.data.next_after_sequence,
    foreignEventsAfterCompletion.payload.data.head_sequence,
  )
})

test('preview agent autoplay emits a self-contained input request', async (context) => {
  const { baseUrl, child } = await startPreviewServer({
    ARTIFEX_PREVIEW_AGENT_AUTOPLAY: '1',
  })
  context.after(() => child.kill())

  const owner = await loginPreview(baseUrl)
  const session = await businessRequest<AgentSessionData>(
    baseUrl,
    '/agent/sessions',
    owner.auth,
    { method: 'POST', body: JSON.stringify({ title: '追问恢复验证' }) },
  )
  const sessionId = session.payload.data.session_id
  const created = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-autoplay-input' },
      body: JSON.stringify({
        workflow_name: 'job_research',
        workflow_version: '1',
        purpose: '验证追问恢复',
        mode: 'ask_me',
        user_message: '验证追问恢复',
      }),
    },
  )

  let suspended = created
  for (let attempt = 0; attempt < 30; attempt += 1) {
    if (suspended.payload.data.status === 'waiting_input') break
    await delay(100)
    suspended = await businessRequest<AgentRunData>(
      baseUrl,
      `/agent/runs/${created.payload.data.run_id}`,
      owner.auth,
    )
  }
  assert.equal(suspended.payload.data.status, 'waiting_input')

  const messages = await businessRequest<{
    items: Array<{
      message_type: string
      pending_input_id: string | null
      content: Record<string, unknown>
    }>
  }>(baseUrl, `/agent/sessions/${sessionId}/messages`, owner.auth)
  const inputRequest = messages.payload.data.items.find(
    (message) => message.message_type === 'input_request',
  )
  assert.ok(inputRequest)
  assert.equal(inputRequest.pending_input_id, suspended.payload.data.pending_input_id)
  assert.equal(
    inputRequest.content.pending_input_version,
    suspended.payload.data.pending_input_version,
  )
  assert.equal(
    inputRequest.content.checkpoint_version,
    suspended.payload.data.checkpoint_version,
  )
  assert.ok(Array.isArray(inputRequest.content.questions))
})

test('preview agent completes version-bound question and approval flow', async (context) => {
  const { baseUrl, child } = await startPreviewServer({
    ARTIFEX_PREVIEW_AGENT_AUTOPLAY: '1',
    ARTIFEX_PREVIEW_AGENT_ACTIONS: '1',
  })
  context.after(() => child.kill())

  const owner = await loginPreview(baseUrl)
  const session = await businessRequest<AgentSessionData>(
    baseUrl,
    '/agent/sessions',
    owner.auth,
    { method: 'POST', body: JSON.stringify({ title: '人工介入闭环' }) },
  )
  const sessionId = session.payload.data.session_id
  const created = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-hitl-run' },
      body: JSON.stringify({
        workflow_name: 'agent_chat',
        workflow_version: '1',
        purpose: '验证人工介入闭环',
        mode: 'ask_me',
        user_message: '验证人工介入闭环',
      }),
    },
  )

  let run = created
  for (let attempt = 0; attempt < 40; attempt += 1) {
    if (run.payload.data.status === 'waiting_input') break
    await delay(100)
    run = await businessRequest<AgentRunData>(
      baseUrl,
      `/agent/runs/${created.payload.data.run_id}`,
      owner.auth,
    )
  }
  assert.equal(run.payload.data.status, 'waiting_input')
  assert.ok(run.payload.data.pending_input_id)
  assert.ok(run.payload.data.pending_input_version)
  assert.ok(run.payload.data.checkpoint_version)

  const answerBody = {
    pending_input_id: run.payload.data.pending_input_id,
    pending_input_version: run.payload.data.pending_input_version,
    expected_checkpoint_version: run.payload.data.checkpoint_version,
    answers: {
      scope: '仅当前岗位',
      evidence_threshold: '0.8',
    },
  }
  const answered = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${run.payload.data.run_id}/messages`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-hitl-answer' },
      body: JSON.stringify(answerBody),
    },
  )
  assert.equal(answered.response.status, 202)

  const answerReplay = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${run.payload.data.run_id}/messages`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-hitl-answer' },
      body: JSON.stringify(answerBody),
    },
  )
  assert.equal(answerReplay.response.status, 202)
  const answerConflict = await businessRequest<unknown>(
    baseUrl,
    `/agent/runs/${run.payload.data.run_id}/messages`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-hitl-answer' },
      body: JSON.stringify({
        ...answerBody,
        answers: { ...answerBody.answers, evidence_threshold: '0.9' },
      }),
    },
  )
  assert.equal(answerConflict.response.status, 409)
  assert.equal(
    answerConflict.payload.error?.code,
    'AGENT_MESSAGE_IDEMPOTENCY_CONFLICT',
  )

  for (let attempt = 0; attempt < 40; attempt += 1) {
    run = await businessRequest<AgentRunData>(
      baseUrl,
      `/agent/runs/${run.payload.data.run_id}`,
      owner.auth,
    )
    if (run.payload.data.status === 'waiting_decision') break
    await delay(100)
  }
  assert.equal(run.payload.data.status, 'waiting_decision')
  assert.ok(run.payload.data.pending_action_id)

  const action = await businessRequest<AgentActionData>(
    baseUrl,
    `/agent/actions/${run.payload.data.pending_action_id}`,
    owner.auth,
  )
  assert.equal(action.response.status, 200)
  assert.equal(action.payload.data.status, 'waiting_decision')
  assert.equal(action.payload.data.run_id, run.payload.data.run_id)

  const decisionBody = {
    outcome: 'approve',
    expected_action_digest: action.payload.data.action_digest,
    expected_action_version: action.payload.data.action_version,
    reason: '同意本地预览操作',
  }
  const decided = await businessRequest<AgentActionData>(
    baseUrl,
    `/agent/actions/${action.payload.data.action_id}/decision`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-hitl-decision' },
      body: JSON.stringify(decisionBody),
    },
  )
  assert.equal(decided.response.status, 202)
  assert.equal(decided.payload.data.current_decision_outcome, 'approve')

  const decisionReplay = await businessRequest<AgentActionData>(
    baseUrl,
    `/agent/actions/${action.payload.data.action_id}/decision`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-hitl-decision' },
      body: JSON.stringify(decisionBody),
    },
  )
  assert.equal(decisionReplay.response.status, 202)
  const decisionConflict = await businessRequest<unknown>(
    baseUrl,
    `/agent/actions/${action.payload.data.action_id}/decision`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-hitl-decision' },
      body: JSON.stringify({ ...decisionBody, outcome: 'deny' }),
    },
  )
  assert.equal(decisionConflict.response.status, 409)
  assert.equal(
    decisionConflict.payload.error?.code,
    'AGENT_DECISION_IDEMPOTENCY_CONFLICT',
  )

  for (let attempt = 0; attempt < 40; attempt += 1) {
    run = await businessRequest<AgentRunData>(
      baseUrl,
      `/agent/runs/${run.payload.data.run_id}`,
      owner.auth,
    )
    if (run.payload.data.status === 'completed') break
    await delay(100)
  }
  assert.equal(run.payload.data.status, 'completed')

  const events = await businessRequest<AgentEventPageData>(
    baseUrl,
    `/agent/runs/${run.payload.data.run_id}/events`,
    owner.auth,
  )
  const eventTypes = events.payload.data.items.map((event) => event.event_type)
  assert.ok(eventTypes.includes('run.input_received'))
  assert.ok(eventTypes.includes('run.action_requested'))
  assert.ok(eventTypes.includes('run.action_decided'))
  assert.ok(eventTypes.includes('run.tool_succeeded'))
  assert.ok(eventTypes.includes('run.completed'))
})

test('preview agent runs gate on agent.run, honour idempotency and stream cursor events', async (context) => {
  const { baseUrl, child } = await startPreviewServer()
  context.after(() => child.kill())

  const owner = await loginPreview(baseUrl)
  const reviewer = await loginPreview(baseUrl, previewReviewer)

  // reviewer is excluded from agent.run unless the workspace opts in.
  const forbidden = await businessRequest<unknown>(
    baseUrl,
    '/agent/sessions',
    reviewer.auth,
    { method: 'POST', body: JSON.stringify({}) },
  )
  assert.equal(forbidden.response.status, 403)

  const session = await businessRequest<AgentSessionData>(
    baseUrl,
    '/agent/sessions',
    owner.auth,
    { method: 'POST', body: JSON.stringify({ title: '岗位研究' }) },
  )
  assert.equal(session.response.status, 201)
  assert.equal(session.payload.data.title, '岗位研究')

  const sessionId = session.payload.data.session_id
  const runBody = JSON.stringify({
    workflow_name: 'job_research',
    workflow_version: '1',
    purpose: '梳理后端工程师岗位要求',
    mode: 'ask_me',
    user_message: '梳理后端工程师岗位要求',
  })

  const missingKey = await businessRequest<unknown>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    { method: 'POST', body: runBody },
  )
  assert.equal(missingKey.response.status, 400)

  const badVersion = await businessRequest<unknown>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-bad-version' },
      body: JSON.stringify({
        workflow_name: 'job_research',
        workflow_version: 'v1',
        purpose: 'x',
        user_message: 'x',
      }),
    },
  )
  assert.equal(badVersion.response.status, 400)

  const rejectedMode = await businessRequest<unknown>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-bad-mode' },
      body: JSON.stringify({
        workflow_name: 'job_research',
        workflow_version: '1',
        purpose: 'x',
        user_message: 'x',
        // The create endpoint only accepts ask_me today.
        mode: 'full_access',
      }),
    },
  )
  assert.equal(rejectedMode.response.status, 400)

  const rejectedBudgetOverride = await businessRequest<unknown>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-budget-override' },
      body: JSON.stringify({
        workflow_name: 'job_research',
        workflow_version: '1',
        purpose: 'x',
        user_message: 'x',
        budget: { max_turns: 1 },
      }),
    },
  )
  assert.equal(rejectedBudgetOverride.response.status, 400)

  const created = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-run-1' },
      body: runBody,
    },
  )
  assert.equal(created.response.status, 202)
  assert.equal(created.payload.data.status, 'queued')
  assert.equal(created.payload.data.effective_mode, 'ask_me')
  assert.equal(created.payload.data.budget_limits.max_turns, 8)

  const runId = created.payload.data.run_id

  // Replaying the same key must return the original run, not create a second.
  const replayed = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-run-1' },
      body: runBody,
    },
  )
  assert.equal(replayed.response.status, 202)
  assert.equal(replayed.payload.data.run_id, runId)

  const conflicting = await businessRequest<unknown>(
    baseUrl,
    `/agent/sessions/${sessionId}/runs`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-run-1' },
      body: JSON.stringify({
        workflow_name: 'job_research',
        workflow_version: '1',
        purpose: '完全不同的目标',
        user_message: '完全不同的目标',
      }),
    },
  )
  assert.equal(conflicting.response.status, 409)

  const firstPage = await businessRequest<AgentEventPageData>(
    baseUrl,
    `/agent/runs/${runId}/events?after_sequence=0&limit=100`,
    owner.auth,
  )
  assert.equal(firstPage.response.status, 200)
  assert.equal(firstPage.payload.data.items.length, 1)
  assert.equal(firstPage.payload.data.items[0].event_type, 'run.created')
  assert.equal(firstPage.payload.data.next_after_sequence, 1)
  assert.equal(firstPage.payload.data.has_more, false)

  // 真实后端把 Idempotency-Key 声明为无默认值的必填 Header
  // （backend/src/artifex/api/routers/agent.py 的 pause/resume/cancel），缺失即 400。
  const pausedWithoutKey = await businessRequest<unknown>(
    baseUrl,
    `/agent/runs/${runId}/pause`,
    owner.auth,
    { method: 'POST', body: JSON.stringify({}) },
  )
  assert.equal(pausedWithoutKey.response.status, 400)
  assert.equal(pausedWithoutKey.payload.error?.code, 'VALIDATION_ERROR')

  const paused = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${runId}/pause`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-pause-1' },
      body: JSON.stringify({ reason: '需要人工核对' }),
    },
  )
  assert.equal(paused.response.status, 202)
  assert.equal(paused.payload.data.status, 'paused')
  const pausedCommandSequence = paused.payload.data.command_sequence

  const pausedReplay = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${runId}/pause`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-pause-1' },
      body: JSON.stringify({ reason: '需要人工核对' }),
    },
  )
  assert.equal(pausedReplay.response.status, 202)
  assert.equal(pausedReplay.payload.data.command_sequence, pausedCommandSequence)

  const pauseIdempotencyConflict = await businessRequest<unknown>(
    baseUrl,
    `/agent/runs/${runId}/pause`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-pause-1' },
      body: JSON.stringify({ reason: '改成另一条原因' }),
    },
  )
  assert.equal(pauseIdempotencyConflict.response.status, 409)
  assert.equal(
    pauseIdempotencyConflict.payload.error?.code,
    'AGENT_CONTROL_IDEMPOTENCY_CONFLICT',
  )

  const pausedNoop = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${runId}/pause`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-pause-2' },
      body: JSON.stringify({}),
    },
  )
  assert.equal(pausedNoop.response.status, 202)
  assert.equal(pausedNoop.payload.data.command_sequence, pausedCommandSequence)

  // The cursor returns only what the client has not seen yet.
  const afterFirst = await businessRequest<AgentEventPageData>(
    baseUrl,
    `/agent/runs/${runId}/events?after_sequence=1&limit=100`,
    owner.auth,
  )
  assert.equal(afterFirst.payload.data.items.length, 1)
  assert.equal(afterFirst.payload.data.items[0].event_type, 'run.paused')
  assert.equal(afterFirst.payload.data.items[0].payload.reason, '需要人工核对')

  const resumed = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${runId}/resume`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-resume-1' },
      body: JSON.stringify({}),
    },
  )
  assert.equal(resumed.response.status, 202)
  assert.equal(resumed.payload.data.status, 'running')
  const resumedCommandSequence = resumed.payload.data.command_sequence

  const resumedReplay = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${runId}/resume`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-resume-1' },
      body: JSON.stringify({}),
    },
  )
  assert.equal(resumedReplay.response.status, 202)
  assert.equal(resumedReplay.payload.data.command_sequence, resumedCommandSequence)

  const cancelled = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${runId}/cancel`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-cancel-1' },
      body: JSON.stringify({ reason: '不再需要' }),
    },
  )
  assert.equal(cancelled.response.status, 202)
  assert.equal(cancelled.payload.data.status, 'cancelled')
  assert.equal(cancelled.payload.data.terminal_reason, '不再需要')
  const cancelledCommandSequence = cancelled.payload.data.command_sequence

  const cancelledReplay = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${runId}/cancel`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-cancel-1' },
      body: JSON.stringify({ reason: '不再需要' }),
    },
  )
  assert.equal(cancelledReplay.response.status, 202)
  assert.equal(cancelledReplay.payload.data.command_sequence, cancelledCommandSequence)

  const cancelledNoop = await businessRequest<AgentRunData>(
    baseUrl,
    `/agent/runs/${runId}/cancel`,
    owner.auth,
    {
      method: 'POST',
      headers: { 'Idempotency-Key': 'key-cancel-2' },
      body: JSON.stringify({}),
    },
  )
  assert.equal(cancelledNoop.response.status, 202)
  assert.equal(cancelledNoop.payload.data.command_sequence, cancelledCommandSequence)

  const foreignRun = await businessRequest<unknown>(
    baseUrl,
    `/agent/runs/${runId}`,
    { ...owner.auth, workspaceId: 'ws_preview_sandbox' },
  )
  assert.equal(foreignRun.response.status, 404)
  assert.equal(foreignRun.payload.error?.code, 'AGENT_RUN_NOT_FOUND')
})
