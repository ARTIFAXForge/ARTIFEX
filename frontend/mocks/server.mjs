import { readFile } from 'node:fs/promises'
import { createServer } from 'node:http'

const host = '127.0.0.1'
const port = Number(process.env.ARTIFEX_PREVIEW_PORT ?? process.argv[2] ?? '4010')
const apiPrefix = '/api/v1'

async function loadExample(name) {
  const url = new URL(`../../contracts/api/examples/${name}`, import.meta.url)
  return JSON.parse(await readFile(url, 'utf8'))
}

const [sourceExample, importExample, importItemExample, jobExample, jobDetailExample, skillExample, reviewExample, auditExample] = await Promise.all([
  loadExample('data-source-list.json'),
  loadExample('import-task-list.json'),
  loadExample('import-task-items.json'),
  loadExample('job-list.json'),
  loadExample('job-detail.json'),
  loadExample('skill-list.json'),
  loadExample('review-item-list.json'),
  loadExample('audit-logs.json'),
])

const now = () => new Date().toISOString()
const meta = (requestId = 'req_preview') => ({ request_id: requestId, timestamp: now() })
const ok = (data, requestId = 'req_preview') => ({ success: true, data, error: null, meta: meta(requestId) })
const fail = (status, code, message, requestId = 'req_preview', headers = {}) => ({ status, body: { success: false, data: null, error: { code, message }, meta: meta(requestId) }, headers })

const dataSources = [...sourceExample.data.items]
const fields = [
  { code: 'artificial_intelligence', display_name: '人工智能', description: '面向智能系统与大模型应用的岗位领域。', status: 'published' },
  { code: 'software_engineering', display_name: '软件工程', description: '覆盖后端、平台与工程效率岗位。', status: 'published' },
  { code: 'data_engineering', display_name: '数据工程', description: '数据平台、治理与分析工程。', status: 'needs_review' },
]
const jobs = [...jobExample.data.items]
const jobDetails = new Map([[jobDetailExample.data.job_id, {
  ...jobDetailExample.data,
  review_status: jobDetailExample.data.status,
  change_reason: null,
  created_at: jobDetailExample.data.updated_at,
  updated_at: jobDetailExample.data.updated_at,
}]] )
const skills = [...skillExample.data.items]
const imports = [...importExample.data.items]
const importItemsByTask = new Map(
  imports.map((task, index) => [
    task.task_id,
    index === 0
      ? importItemExample.data.items.map((item) => ({
          ...item,
          status: task.status === 'pending' ? 'accepted' : item.status,
          error_code: task.status === 'pending' ? null : item.error_code,
          error_message: task.status === 'pending' ? null : item.error_message,
          updated_at: task.updated_at,
        }))
      : [],
  ]),
)
const reviews = [...reviewExample.data.items]
const audits = [...auditExample.data.items]
const graphSnapshots = new Map()

const reviewTransitions = {
  draft: { submit: 'needs_review' },
  needs_review: {
    approve: 'approved',
    reject: 'rejected',
    withdraw: 'draft',
  },
  approved: { publish: 'published', withdraw: 'draft' },
  rejected: { submit: 'needs_review' },
  published: { archive: 'archived' },
  archived: {},
}
const reviewActions = new Set([
  'submit',
  'approve',
  'reject',
  'withdraw',
  'publish',
  'archive',
])
const reviewStatuses = new Set(Object.keys(reviewTransitions))
const reviewRequestFields = new Set(['action', 'expected_status', 'note'])
const reviewRoles = new Set(['owner', 'admin', 'reviewer'])
const reviewEditRoles = new Set(['owner', 'admin', 'data_manager'])
const loginRequestFields = new Set(['email', 'password'])
const invitationRequestFields = new Set(['token', 'password', 'display_name'])
const organizationRequestFields = new Set(['organization_name', 'workspace_name'])
const bootstrapRequestFields = new Set([
  'email',
  'password',
  'display_name',
  'organization_name',
  'workspace_name',
])
const emailPattern = /^[^\s@]+@[^\s@]+\.[^\s@]+$/u

let sequence = 1
function nextId(prefix) {
  sequence += 1
  return `${prefix}_preview_${sequence}`
}

const sessionCookieName = 'artifex_session'
const csrfCookieName = 'artifex_csrf'
const previewAuthMethods = [
  { id: 'password', type: 'local', display_name: '密码登录' },
  { id: 'feishu', type: 'sso', display_name: '飞书' },
  { id: 'dingtalk', type: 'sso', display_name: '钉钉' },
  { id: 'wechat', type: 'sso', display_name: '微信' },
]
const previewSSOProviders = {
  feishu: {
    display_name: '飞书',
    authorization_host: 'accounts.feishu.cn',
  },
  dingtalk: {
    display_name: '钉钉',
    authorization_host: 'login.dingtalk.com',
  },
  wechat: {
    display_name: '微信',
    authorization_host: 'open.weixin.qq.com',
  },
}
const loginWindowMs = Number(process.env.ARTIFEX_PREVIEW_LOGIN_WINDOW_MS ?? 5 * 60 * 1000)
const loginLockoutMs = Number(process.env.ARTIFEX_PREVIEW_LOGIN_LOCKOUT_MS ?? 15 * 60 * 1000)
const loginFailuresByAccount = new Map()
const loginFailuresByIp = new Map()
const sessions = new Map()
const usersById = new Map()
const usersByEmail = new Map()
const ssoIdentitiesByUser = new Map()
const invitations = new Map([
  [
    'preview-invitation-token-0000000001',
    {
      email: 'invited.preview@example.com',
      role: 'reviewer',
      workspace: {
        organization_id: 'org_preview',
        organization_name: 'ARTIFEX Preview',
        workspace_id: 'ws_preview_primary',
        workspace_name: '岗位研究',
      },
      expires_at: new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString(),
      accepted: false,
    },
  ],
  [
    'preview-existing-owner-invitation-token-0001',
    {
      email: 'owner@example.com',
      role: 'analyst',
      workspace: {
        organization_id: 'org_preview_invited',
        organization_name: '邀请验收组织',
        workspace_id: 'ws_preview_invited',
        workspace_name: '邀请验证区',
      },
      expires_at: new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString(),
      accepted: false,
    },
  ],
])

function addPreviewUser(user) {
  usersById.set(user.user_id, user)
  if (user.email) usersByEmail.set(user.email.toLowerCase(), user)
  ssoIdentitiesByUser.set(
    user.user_id,
    new Map(
      user.sso_identities?.map((identity) => [identity.provider, identity]) ?? [],
    ),
  )
}

addPreviewUser({
  user_id: 'usr_preview_owner',
  email: 'owner@example.com',
  password: 'preview-owner-password',
  display_name: '预览管理员',
  bootstrap: false,
  bootstrap_consumed: false,
  workspaces: [
    {
      organization_id: 'org_preview',
      organization_name: 'ARTIFEX Preview',
      workspace_id: 'ws_preview_primary',
      workspace_name: '岗位研究',
      role: 'owner',
    },
    {
      organization_id: 'org_preview',
      organization_name: 'ARTIFEX Preview',
      workspace_id: 'ws_preview_sandbox',
      workspace_name: '验证沙箱',
      role: 'admin',
    },
  ],
  sso_identities: [
    {
      provider: 'feishu',
      display_name: '预览管理员',
      bound_at: new Date(Date.now() - 7 * 24 * 60 * 60 * 1000).toISOString(),
    },
  ],
})

addPreviewUser({
  user_id: 'usr_preview_bootstrap',
  email: 'bootstrap-owner@example.com',
  password: 'preview-bootstrap-password',
  display_name: 'Initial Owner',
  bootstrap: true,
  bootstrap_consumed: false,
  workspaces: [
    {
      organization_id: 'org_preview_bootstrap',
      organization_name: 'ARTIFEX',
      workspace_id: 'ws_preview_bootstrap',
      workspace_name: 'Default Workspace',
      role: 'owner',
    },
  ],
})

addPreviewUser({
  user_id: 'usr_preview_reviewer',
  email: 'reviewer@example.com',
  password: 'preview-reviewer-password',
  display_name: '预览审核员',
  bootstrap: false,
  bootstrap_consumed: false,
  workspaces: [
    {
      organization_id: 'org_preview',
      organization_name: 'ARTIFEX Preview',
      workspace_id: 'ws_preview_primary',
      workspace_name: '岗位研究',
      role: 'reviewer',
    },
  ],
})

addPreviewUser({
  user_id: 'usr_preview_data_manager',
  email: 'data-manager@example.com',
  password: 'preview-data-manager-password',
  display_name: '预览数据管理员',
  bootstrap: false,
  bootstrap_consumed: false,
  workspaces: [
    {
      organization_id: 'org_preview',
      organization_name: 'ARTIFEX Preview',
      workspace_id: 'ws_preview_primary',
      workspace_name: '岗位研究',
      role: 'data_manager',
    },
  ],
})

addPreviewUser({
  user_id: 'usr_preview_unassigned',
  email: 'unassigned@example.com',
  password: 'preview-unassigned-password',
  display_name: '待分配用户',
  bootstrap: false,
  bootstrap_consumed: false,
  workspaces: [],
})

function parseCookies(request) {
  return Object.fromEntries(
    String(request.headers.cookie ?? '')
      .split(';')
      .map((entry) => entry.trim())
      .filter(Boolean)
      .map((entry) => {
        const separator = entry.indexOf('=')
        return separator === -1
          ? [entry, '']
          : [entry.slice(0, separator), entry.slice(separator + 1)]
      }),
  )
}

function sessionCookie(token, expiresAt) {
  return `${sessionCookieName}=${token}; Path=/api/v1; HttpOnly; SameSite=Lax; Expires=${new Date(expiresAt).toUTCString()}`
}

function csrfCookie(token, expiresAt) {
  return `${csrfCookieName}=${token}; Path=/; SameSite=Lax; Expires=${new Date(expiresAt).toUTCString()}`
}

function expiredSessionCookie() {
  return `${sessionCookieName}=; Path=/api/v1; HttpOnly; SameSite=Lax; Max-Age=0`
}

function expiredCsrfCookie() {
  return `${csrfCookieName}=; Path=/; SameSite=Lax; Max-Age=0`
}

function issueSession(user, bootstrapRestricted = user.bootstrap) {
  const token = nextId('session')
  const session = {
    session_id: nextId('ses'),
    token,
    csrf_token: nextId('csrf'),
    user_id: user.user_id,
    bootstrap_restricted: bootstrapRestricted,
    expires_at: new Date(Date.now() + (bootstrapRestricted ? 15 * 60 * 1000 : 12 * 60 * 60 * 1000)).toISOString(),
    revoked: false,
  }
  sessions.set(token, session)
  return session
}

function sessionData(session, user) {
  return {
    user_id: user.user_id,
    email: user.email,
    display_name: user.display_name,
    csrf_token: session.csrf_token,
    expires_at: session.expires_at,
    requires_bootstrap_completion: session.bootstrap_restricted,
  }
}

function currentSession(request) {
  const token = parseCookies(request)[sessionCookieName]
  const session = token ? sessions.get(token) : null
  const user = session ? usersById.get(session.user_id) : null
  if (
    !session ||
    session.revoked ||
    Date.parse(session.expires_at) <= Date.now() ||
    !user
  ) {
    if (session) session.revoked = true
    return fail(401, 'HTTP_401', '需要登录', 'req_preview_unauthorized')
  }
  return { session, user }
}

function requireCsrf(request, session) {
  if (request.headers['x-csrf-token'] !== session.csrf_token) {
    return fail(403, 'HTTP_403', 'CSRF 令牌无效', 'req_preview_csrf')
  }
  return null
}

function authorizeBusinessRequest(request, method) {
  const identity = currentSession(request)
  if (identity.status) return identity
  if (identity.session.bootstrap_restricted) {
    return fail(403, 'HTTP_403', '首次登录必须先完成 owner 账号初始化', 'req_preview_bootstrap_restricted')
  }
  const workspaceId = request.headers['x-workspace-id']
  if (!workspaceId) {
    return fail(400, 'HTTP_400', '缺少 Workspace 标识', 'req_preview_workspace_required')
  }
  const workspace = identity.user.workspaces.find((item) => item.workspace_id === workspaceId)
  if (!workspace) {
    return fail(403, 'HTTP_403', '无权访问当前 Workspace', 'req_preview_workspace_forbidden')
  }
  if (!['GET', 'HEAD', 'OPTIONS', 'TRACE'].includes(method)) {
    const csrfError = requireCsrf(request, identity.session)
    if (csrfError) return csrfError
  }
  return { ...identity, workspace }
}

function reserveLoginBucket(buckets, key, threshold, timestamp) {
  const current = buckets.get(key)

  if (current?.locked_until > timestamp) {
    return { state: current, limited: true }
  }

  const state =
    !current || timestamp - current.window_started_at >= loginWindowMs
      ? { attempts: 0, window_started_at: timestamp, locked_until: 0 }
      : current

  state.attempts += 1
  if (state.attempts > threshold) {
    state.locked_until = timestamp + loginLockoutMs
  }
  buckets.set(key, state)
  return { state, limited: state.locked_until > timestamp }
}

function retryAfterSeconds(state, timestamp) {
  return Math.max(1, Math.ceil((state.locked_until - timestamp) / 1000))
}

function reserveLoginAttempt(request, email) {
  const timestamp = Date.now()
  const accountKey = email.toLowerCase()
  const ipKey = request.socket.remoteAddress ?? 'unknown'
  const account = reserveLoginBucket(
    loginFailuresByAccount,
    accountKey,
    5,
    timestamp,
  )
  const ip = reserveLoginBucket(loginFailuresByIp, ipKey, 30, timestamp)
  const limitedState = account.limited ? account.state : ip.limited ? ip.state : null

  return {
    accountKey,
    ipKey,
    error: limitedState
      ? fail(
          429,
          'HTTP_429',
          '登录尝试过于频繁，请稍后重试',
          'req_preview_login_limited',
          { 'Retry-After': String(retryAfterSeconds(limitedState, timestamp)) },
        )
      : null,
  }
}

function releaseSuccessfulLogin(reservation) {
  const ipState = loginFailuresByIp.get(reservation.ipKey)
  const timestamp = Date.now()

  // reserveLoginAttempt rejects active or newly-created IP locks before
  // credentials are checked. Keep that lock intact if this invariant is ever
  // violated instead of allowing a successful account to clear a shared lock.
  if (ipState?.locked_until > timestamp) return

  loginFailuresByAccount.delete(reservation.accountKey)
  if (!ipState) return

  // Undo only this request's optimistic IP reservation. Failures from other
  // accounts on the same address must continue to count toward the shared cap.
  const attempts = Math.max(0, ipState.attempts - 1)
  if (attempts === 0) {
    loginFailuresByIp.delete(reservation.ipKey)
  } else {
    loginFailuresByIp.set(reservation.ipKey, {
      ...ipState,
      attempts,
      locked_until: 0,
    })
  }
}

function pageData(items, requestUrl) {
  const page = Math.max(1, Number(requestUrl.searchParams.get('page') ?? '1'))
  const pageSize = Math.max(1, Math.min(100, Number(requestUrl.searchParams.get('page_size') ?? '20')))
  const start = (page - 1) * pageSize
  const visible = items.slice(start, start + pageSize)
  return { items: visible, page, page_size: pageSize, total: items.length, has_next: start + pageSize < items.length }
}

async function readJson(request) {
  let body = ''
  for await (const chunk of request) body += chunk
  return body ? JSON.parse(body) : {}
}

function findById(items, key, value) {
  return items.find((item) => item[key] === value)
}

function canRunReviewTransition(role, action) {
  return (action === 'approve' || action === 'reject'
    ? reviewRoles
    : reviewEditRoles
  ).has(role)
}

function reviewAllowedActions(status) {
  return Object.keys(reviewTransitions[status] ?? {})
}

function ssoAuthorization(provider, operation) {
  const configuration = previewSSOProviders[provider]
  if (!configuration) return null
  const state = nextId(`sso_${operation}_${provider}`)
  return {
    provider,
    operation,
    authorization_url: `https://${configuration.authorization_host}/oauth2/authorize?state=${encodeURIComponent(state)}`,
    expires_at: new Date(Date.now() + 10 * 60 * 1000).toISOString(),
  }
}

function ssoIdentityItems(user) {
  const identities = ssoIdentitiesByUser.get(user.user_id) ?? new Map()
  return Object.entries(previewSSOProviders).map(([provider, configuration]) => {
    const identity = identities.get(provider)
    return {
      provider,
      display_name: configuration.display_name,
      enabled: true,
      bound: Boolean(identity),
      identity: identity
        ? {
            display_name: identity.display_name,
            bound_at: identity.bound_at,
          }
        : null,
    }
  })
}

function graphJob(jobId) {
  const job = jobs.find((item) => item.job_id === jobId)
  if (!job) return null
  return {
    job: { job_id: job.job_id, name: job.job_name, field: job.field, level: job.level, status: job.status },
    field: { code: job.field, display_name: fields.find((item) => item.code === job.field)?.display_name ?? job.field },
    skills: [{ relationship: { type: 'requires_skill', weight: 0.9, confidence: 0.94 }, skill: { skill_id: 'skill_python', name: 'Python' } }, { relationship: { type: 'requires_skill', weight: 0.82, confidence: 0.9 }, skill: { skill_id: 'skill_rag', name: 'RAG' } }],
    evidences: [{ evidence: { evidence_id: 'ev_preview_001', text_span: '熟悉 Python 与检索增强生成' }, source: { source_id: 'src_job_board_001', name: '示例招聘网站' } }],
  }
}

function graphField(fieldCode) {
  const field = fields.find((item) => item.code === fieldCode)
  if (!field) return null
  const fieldJobs = jobs.filter((item) => item.field === field.code)
  return {
    field: { code: field.code, display_name: field.display_name, description: field.description },
    jobs: fieldJobs.map((job) => ({ job_id: job.job_id, name: job.job_name, level: job.level, status: job.status })),
    skill_edges: [{ relationship: { type: 'requires_skill', weight: 0.84, confidence: 0.91 }, skill: { skill_id: 'skill_python', name: 'Python' } }],
    evidences_by_job: Object.fromEntries(fieldJobs.map((job) => [job.job_id, []])),
  }
}

function handleRoute(method, pathname, requestUrl, body, request) {
  const parts = pathname.slice(apiPrefix.length).split('/').filter(Boolean).map((part) => decodeURIComponent(part))

  if (method === 'GET' && parts.join('/') === 'health') return { status: 200, body: ok({ status: 'ok', service: 'artifex-preview', version: 'local-preview' }, 'req_preview_health') }
  if (method === 'GET' && parts.join('/') === 'health/dependencies') return { status: 200, body: ok({ status: 'ok', dependencies: { postgres: { status: 'ok', latency_ms: 2, transport: 'preview' }, neo4j: { status: 'ok', latency_ms: 3, transport: 'preview' }, vector_store: { status: 'ok', latency_ms: 4, collections: 3, transport: 'qdrant-preview' }, llm: { status: 'ok', latency_ms: 6, model: 'preview-model', transport: 'preview' } } }, 'req_preview_dependencies') }

  if (method === 'GET' && parts.join('/') === 'auth/methods') {
    return { status: 200, body: ok({ methods: previewAuthMethods }, 'req_preview_auth_methods') }
  }

  if (method === 'GET' && parts.join('/') === 'auth/providers') {
    return fail(404, 'HTTP_404', 'Not Found', 'req_preview_auth_providers_removed')
  }

  if (
    method === 'GET' &&
    parts.length === 4 &&
    parts[0] === 'auth' &&
    parts[1] === 'sso' &&
    parts[3] === 'authorize'
  ) {
    const authorization = ssoAuthorization(parts[2], 'login')
    return authorization
      ? { status: 200, body: ok(authorization, 'req_preview_sso_login') }
      : fail(400, 'UNSUPPORTED_SSO_PROVIDER', '当前不支持该第三方登录方式', 'req_preview_sso_unsupported')
  }

  if (method === 'POST' && parts.join('/') === 'auth/login') {
    if (
      body === null ||
      typeof body !== 'object' ||
      Array.isArray(body) ||
      Object.keys(body).some((field) => !loginRequestFields.has(field)) ||
      typeof body.email !== 'string' ||
      body.email.length > 254 ||
      !emailPattern.test(body.email.trim()) ||
      typeof body.password !== 'string' ||
      body.password.length < 1 ||
      body.password.length > 128
    ) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_login_validation')
    }
    const email = body.email.trim().toLowerCase()
    const reservation = reserveLoginAttempt(request, email)
    if (reservation.error) return reservation.error
    const user = usersByEmail.get(email)
    if (!user || user.password !== body.password || (user.bootstrap && user.bootstrap_consumed)) {
      return fail(401, 'HTTP_401', '邮箱或密码错误', 'req_preview_login_failed')
    }
    releaseSuccessfulLogin(reservation)
    if (user.bootstrap) user.bootstrap_consumed = true
    const session = issueSession(user)
    return {
      status: 200,
      body: ok(sessionData(session, user), 'req_preview_login'),
      headers: {
        'Set-Cookie': [
          sessionCookie(session.token, session.expires_at),
          csrfCookie(session.csrf_token, session.expires_at),
        ],
      },
    }
  }

  if (method === 'GET' && parts.join('/') === 'auth/me') {
    const identity = currentSession(request)
    if (identity.status) return identity
    return {
      status: 200,
      body: ok({
        auth_kind: 'session',
        user_id: identity.user.user_id,
        email: identity.user.email,
        display_name: identity.user.display_name,
        bootstrap_restricted: identity.session.bootstrap_restricted,
        workspaces: identity.user.workspaces,
      }, 'req_preview_auth_me'),
    }
  }

  if (method === 'POST' && parts.join('/') === 'auth/logout') {
    const identity = currentSession(request)
    if (identity.status) return identity
    const csrfError = requireCsrf(request, identity.session)
    if (csrfError) return csrfError
    identity.session.revoked = true
    return {
      status: 204,
      headers: {
        'Set-Cookie': [expiredSessionCookie(), expiredCsrfCookie()],
      },
    }
  }

  if (method === 'POST' && parts.join('/') === 'auth/bootstrap/complete') {
    const identity = currentSession(request)
    if (identity.status) return identity
    const csrfError = requireCsrf(request, identity.session)
    if (csrfError) return csrfError
    if (!identity.session.bootstrap_restricted) {
      return fail(409, 'HTTP_409', 'owner 账号已经完成初始化', 'req_preview_bootstrap_conflict')
    }
    if (
      body === null ||
      typeof body !== 'object' ||
      Array.isArray(body) ||
      Object.keys(body).some((field) => !bootstrapRequestFields.has(field)) ||
      [...bootstrapRequestFields].some(
        (field) => typeof body[field] !== 'string' || !body[field].trim(),
      ) ||
      body.email.length > 254 ||
      !emailPattern.test(body.email.trim()) ||
      [body.display_name, body.organization_name, body.workspace_name].some(
        (value) => value.trim().length > 200,
      )
    ) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_bootstrap_validation')
    }
    if (body.password.length < 15 || body.password.length > 128) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_bootstrap_password')
    }
    const nextEmail = body.email.trim().toLowerCase()
    const conflict = usersByEmail.get(nextEmail)
    if (conflict && conflict.user_id !== identity.user.user_id) {
      return fail(409, 'HTTP_409', '该邮箱已被使用', 'req_preview_bootstrap_email')
    }
    usersByEmail.delete(identity.user.email.toLowerCase())
    identity.user.email = nextEmail
    identity.user.password = body.password
    identity.user.display_name = body.display_name.trim()
    identity.user.bootstrap = false
    identity.user.workspaces = identity.user.workspaces.map((workspace) => ({
      ...workspace,
      organization_name: body.organization_name.trim(),
      workspace_name: body.workspace_name.trim(),
    }))
    usersByEmail.set(nextEmail, identity.user)
    identity.session.revoked = true
    const session = issueSession(identity.user, false)
    return {
      status: 200,
      body: ok(sessionData(session, identity.user), 'req_preview_bootstrap_complete'),
      headers: {
        'Set-Cookie': [
          sessionCookie(session.token, session.expires_at),
          csrfCookie(session.csrf_token, session.expires_at),
        ],
      },
    }
  }

  if (method === 'POST' && parts.join('/') === 'auth/invitations/accept') {
    if (
      body === null ||
      typeof body !== 'object' ||
      Array.isArray(body) ||
      Object.keys(body).some((field) => !invitationRequestFields.has(field)) ||
      [...invitationRequestFields].some((field) => typeof body[field] !== 'string') ||
      body.token.length < 32 ||
      body.token.length > 200 ||
      body.password.length < 15 ||
      body.password.length > 128 ||
      !body.display_name.trim() ||
      body.display_name.trim().length > 200
    ) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_invitation_validation')
    }

    const invitation = invitations.get(body.token)
    if (
      !invitation ||
      invitation.accepted ||
      Date.parse(invitation.expires_at) <= Date.now()
    ) {
      return fail(410, 'HTTP_410', '邀请无效或已过期', 'req_preview_invitation_gone')
    }

    let user = usersByEmail.get(invitation.email)
    if (user && user.password !== body.password) {
      return fail(401, 'HTTP_401', '已有账号密码错误', 'req_preview_invitation_credentials')
    }
    if (!user) {
      user = {
        user_id: nextId('usr'),
        email: invitation.email,
        password: body.password,
        display_name: body.display_name.trim(),
        bootstrap: false,
        bootstrap_consumed: false,
        workspaces: [],
      }
      addPreviewUser(user)
    }
    if (
      !user.workspaces.some(
        (workspace) => workspace.workspace_id === invitation.workspace.workspace_id,
      )
    ) {
      user.workspaces.push({
        ...invitation.workspace,
        role: invitation.role,
      })
    }
    invitation.accepted = true
    const session = issueSession(user, false)
    return {
      status: 200,
      body: ok(sessionData(session, user), 'req_preview_invitation_accepted'),
      headers: {
        'Set-Cookie': [
          sessionCookie(session.token, session.expires_at),
          csrfCookie(session.csrf_token, session.expires_at),
        ],
      },
    }
  }

  if (method === 'POST' && parts.join('/') === 'organizations') {
    const identity = currentSession(request)
    if (identity.status) return identity
    const csrfError = requireCsrf(request, identity.session)
    if (csrfError) return csrfError
    if (identity.session.bootstrap_restricted) {
      return fail(403, 'HTTP_403', '首次登录必须先完成 owner 账号初始化', 'req_preview_organization_restricted')
    }
    if (
      body === null ||
      typeof body !== 'object' ||
      Array.isArray(body) ||
      Object.keys(body).some((field) => !organizationRequestFields.has(field)) ||
      [...organizationRequestFields].some(
        (field) =>
          typeof body[field] !== 'string' ||
          !body[field].trim() ||
          body[field].trim().length > 200,
      )
    ) {
      return fail(400, 'VALIDATION_ERROR', '请求参数不合法', 'req_preview_organization_validation')
    }

    const organizationId = nextId('org')
    const workspaceId = nextId('ws')
    const organizationName = body.organization_name.trim()
    const workspaceName = body.workspace_name.trim()
    const workspaceAccess = {
      organization_id: organizationId,
      organization_name: organizationName,
      workspace_id: workspaceId,
      workspace_name: workspaceName,
      role: 'owner',
    }
    identity.user.workspaces.push(workspaceAccess)
    return {
      status: 201,
      body: ok(
        {
          organization: {
            organization_id: organizationId,
            name: organizationName,
            slug: organizationName.toLowerCase().replace(/[^a-z0-9]+/gu, '-').replace(/^-|-$/gu, '') || organizationId,
            workspaces: [
              {
                workspace_id: workspaceId,
                organization_id: organizationId,
                name: workspaceName,
                slug: workspaceName.toLowerCase().replace(/[^a-z0-9]+/gu, '-').replace(/^-|-$/gu, '') || workspaceId,
                reviewer_can_run_agent: false,
                role: 'owner',
              },
            ],
          },
        },
        'req_preview_organization_created',
      ),
    }
  }

  if (
    parts[0] === 'users' &&
    parts[1] === 'me' &&
    parts[2] === 'sso-identities'
  ) {
    const identity = currentSession(request)
    if (identity.status) return identity

    if (method === 'GET' && parts.length === 3) {
      return {
        status: 200,
        body: ok(
          { identities: ssoIdentityItems(identity.user) },
          'req_preview_sso_identities',
        ),
      }
    }

    const csrfError = requireCsrf(request, identity.session)
    if (csrfError) return csrfError
    const provider = parts[3]
    if (!previewSSOProviders[provider]) {
      return fail(400, 'UNSUPPORTED_SSO_PROVIDER', '当前不支持该第三方登录方式', 'req_preview_sso_unsupported')
    }
    const identities = ssoIdentitiesByUser.get(identity.user.user_id) ?? new Map()

    if (method === 'POST' && parts[4] === 'authorize' && parts.length === 5) {
      if (identities.has(provider)) {
        return fail(409, 'SSO_PROVIDER_ALREADY_BOUND', '当前账号已经绑定该登录方式', 'req_preview_sso_already_bound')
      }
      const authorization = ssoAuthorization(provider, 'bind')
      return { status: 200, body: ok(authorization, 'req_preview_sso_bind') }
    }

    if (method === 'DELETE' && parts.length === 4) {
      const removed = identities.delete(provider)
      ssoIdentitiesByUser.set(identity.user.user_id, identities)
      return {
        status: 200,
        body: ok({ provider, removed }, 'req_preview_sso_unbind'),
      }
    }
  }

  const access = authorizeBusinessRequest(request, method)
  if (access.status) return access

  if (parts[0] === 'data-sources') {
    if (method === 'GET' && parts.length === 1) {
      const sourceType = requestUrl.searchParams.get('source_type')
      const filtered = sourceType ? dataSources.filter((item) => item.source_type === sourceType) : dataSources
      return { status: 200, body: ok(pageData(filtered, requestUrl), 'req_preview_sources') }
    }
    if (method === 'POST' && parts.length === 1) {
      if (!body.name || !body.source_type || !body.trust_level) return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      const duplicate = dataSources.some((item) => item.name === body.name && item.source_type === body.source_type)
      if (duplicate) return fail(409, 'DATA_SOURCE_ALREADY_EXISTS', '同名且同类型的数据源已存在')
      const source = { source_id: nextId('src'), name: body.name, source_type: body.source_type, base_url: body.base_url ?? null, license: body.license ?? null, trust_level: body.trust_level, description: body.description ?? null, status: 'active' }
      dataSources.unshift(source)
      return { status: 201, body: ok(source, 'req_preview_source_created') }
    }
  }

  if (parts[0] === 'imports') {
    if (method === 'GET' && parts.length === 1) {
      let filtered = imports
      const status = requestUrl.searchParams.get('status')
      const sourceId = requestUrl.searchParams.get('source_id')
      if (status) filtered = filtered.filter((item) => item.status === status)
      if (sourceId) filtered = filtered.filter((item) => item.source_id === sourceId)
      return { status: 200, body: ok(pageData(filtered, requestUrl), 'req_preview_imports') }
    }
    if (method === 'POST' && parts[1] === 'job-postings') {
      if (!body.source_id || !Array.isArray(body.items) || body.items.length === 0) return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      if (!dataSources.some((item) => item.source_id === body.source_id)) return fail(404, 'DATA_SOURCE_NOT_FOUND', '指定的数据源不存在')
      const timestamp = now()
      const task = { task_id: nextId('task_import'), source_id: body.source_id, task_type: 'import_job_postings', status: 'succeeded', progress: 1, accepted_count: body.items.length, rejected_count: 0, processed_count: body.items.length, failed_count: 0, message: '本地演示任务已完成', created_at: timestamp, updated_at: timestamp }
      imports.unshift(task)
      importItemsByTask.set(task.task_id, body.items.map((item) => ({
        item_id: sequence++,
        raw_posting_id: nextId('raw_job'),
        external_id: item.external_id,
        title: item.title,
        status: 'succeeded',
        error_code: null,
        error_message: null,
        created_at: timestamp,
        updated_at: timestamp,
      })))
      return { status: 202, body: ok({ task_id: task.task_id, status: task.status, accepted_count: task.accepted_count, rejected_count: 0 }, 'req_preview_import_accepted') }
    }
    if (parts[1] && method === 'GET' && parts.length === 2) {
      const task = findById(imports, 'task_id', parts[1])
      if (!task) return fail(404, 'IMPORT_TASK_NOT_FOUND', '导入任务不存在')
      const result = task.status === 'succeeded'
        ? { created_count: task.processed_count - task.failed_count, rejected_count: task.rejected_count }
        : null
      return { status: 200, body: ok({ task_id: task.task_id, task_type: task.task_type, status: task.status, progress: task.progress, message: task.message, result_id: null, result, created_at: task.created_at, updated_at: task.updated_at }, 'req_preview_import_detail') }
    }
    if (parts[1] && method === 'GET' && parts[2] === 'items') {
      const task = findById(imports, 'task_id', parts[1])
      if (!task) return fail(404, 'IMPORT_TASK_NOT_FOUND', '导入任务不存在')
      let items = importItemsByTask.get(task.task_id) ?? []
      const status = requestUrl.searchParams.get('status')
      if (status) items = items.filter((item) => item.status === status)
      return { status: 200, body: ok(pageData(items, requestUrl), 'req_preview_import_items') }
    }
    if (parts[1] && method === 'POST' && (parts[2] === 'rerun' || parts[2] === 'retry-failed')) {
      const task = findById(imports, 'task_id', parts[1])
      if (!task) return fail(404, 'IMPORT_TASK_NOT_FOUND', '导入任务不存在')
      const sourceItems = importItemsByTask.get(task.task_id) ?? []
      const isRetryFailed = parts[2] === 'retry-failed'
      if (!isRetryFailed && !['succeeded', 'failed', 'cancelled'].includes(task.status)) return fail(409, 'IMPORT_TASK_NOT_RERUNNABLE', '导入任务尚未结束，不能重新运行')
      const selectedItems = isRetryFailed
        ? sourceItems.filter((item) => item.status === 'failed')
        : sourceItems
      if (isRetryFailed && selectedItems.length === 0) return fail(409, 'IMPORT_TASK_NOT_RERUNNABLE', '当前任务没有可重试的失败条目')
      const timestamp = now()
      const next = { ...task, task_id: nextId('task_import'), status: 'pending', progress: 0, accepted_count: selectedItems.length, rejected_count: 0, processed_count: 0, failed_count: 0, message: isRetryFailed ? '失败条目已重新入队' : '任务已重新入队', created_at: timestamp, updated_at: timestamp }
      imports.unshift(next)
      importItemsByTask.set(next.task_id, selectedItems.map((item) => ({ ...item, item_id: sequence++, raw_posting_id: null, status: 'accepted', error_code: null, error_message: null, created_at: timestamp, updated_at: timestamp })))
      return { status: 202, body: ok({ task_id: next.task_id, status: next.status, accepted_count: next.accepted_count, rejected_count: next.rejected_count }, 'req_preview_import_retry') }
    }
  }

  if (parts[0] === 'fields') {
    if (method === 'GET' && parts.length === 1) {
      const status = requestUrl.searchParams.get('status')
      const filtered = status ? fields.filter((item) => item.status === status) : fields
      return { status: 200, body: ok(pageData(filtered, requestUrl), 'req_preview_fields') }
    }
    if (method === 'POST' && parts.length === 1) {
      if (!body.code || !body.display_name) return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      if (fields.some((item) => item.code === body.code)) return fail(409, 'OCCUPATION_FIELD_ALREADY_EXISTS', '领域代码已存在')
      const field = { code: body.code, display_name: body.display_name, description: body.description ?? null, status: 'draft' }
      fields.unshift(field)
      return { status: 201, body: ok(field, 'req_preview_field_created') }
    }
    if (parts[1] && method === 'GET' && parts.length === 2) {
      const field = findById(fields, 'code', parts[1])
      return field ? { status: 200, body: ok(field, 'req_preview_field_detail') } : fail(404, 'OCCUPATION_FIELD_NOT_FOUND', '领域不存在')
    }
    if (parts[1] && method === 'PATCH' && parts.length === 2) {
      const field = findById(fields, 'code', parts[1])
      if (!field) return fail(404, 'OCCUPATION_FIELD_NOT_FOUND', '领域不存在')
      Object.assign(field, {
        display_name: body.display_name ?? field.display_name,
        description: Object.hasOwn(body, 'description') ? body.description : field.description,
      })
      return { status: 200, body: ok(field, 'req_preview_field_updated') }
    }
  }

  if (parts[0] === 'jobs') {
    if (method === 'GET' && parts.length === 1) {
      let filtered = jobs
      const keyword = requestUrl.searchParams.get('keyword')?.toLowerCase()
      const field = requestUrl.searchParams.get('field')
      const level = requestUrl.searchParams.get('level')
      const status = requestUrl.searchParams.get('status')
      if (keyword) filtered = filtered.filter((item) => item.job_name.toLowerCase().includes(keyword))
      if (field) filtered = filtered.filter((item) => item.field === field)
      if (level) filtered = filtered.filter((item) => item.level === level)
      if (status) filtered = filtered.filter((item) => item.status === status)
      return { status: 200, body: ok(pageData(filtered, requestUrl), 'req_preview_jobs') }
    }
    if (method === 'POST' && parts.length === 1) {
      const jobId = nextId('job')
      const job = { job_id: jobId, job_name: body.job_name ?? '未命名岗位', normalized_name: String(body.job_name ?? 'job').toLowerCase().replace(/\s+/g, '_'), field: body.field ?? fields[0].code, level: body.level ?? 'intermediate', status: 'draft', confidence: 0.5, updated_at: now() }
      jobs.unshift(job)
      jobDetails.set(jobId, { ...job, job_version_id: nextId('jv'), version: 1, definition: body.definition ?? '', review_status: 'draft', change_reason: null, core_responsibilities: body.core_responsibilities ?? [], application_scenarios: body.application_scenarios ?? [], required_skills: body.required_skills ?? [], preferred_skills: body.preferred_skills ?? [], created_at: now(), updated_at: now() })
      return { status: 201, body: ok({ job_id: jobId, status: 'draft', version: 1, change_log_id: nextId('change') }, 'req_preview_job_created') }
    }
    if (parts[1] && method === 'GET' && parts.length === 2) {
      const detail = jobDetails.get(parts[1])
      return detail ? { status: 200, body: ok(detail, 'req_preview_job_detail') } : fail(404, 'JOB_NOT_FOUND', '岗位不存在')
    }
    if (parts[1] && method === 'PATCH' && parts.length === 2) {
      const detail = jobDetails.get(parts[1])
      if (!detail) return fail(404, 'JOB_NOT_FOUND', '岗位不存在')
      Object.assign(detail, { definition: body.definition ?? detail.definition, core_responsibilities: body.core_responsibilities ?? detail.core_responsibilities, application_scenarios: body.application_scenarios ?? detail.application_scenarios, required_skills: body.required_skills ?? detail.required_skills, preferred_skills: body.preferred_skills ?? detail.preferred_skills, change_reason: body.change_reason ?? null, version: detail.version + 1, updated_at: now() })
      const summary = jobs.find((item) => item.job_id === parts[1])
      if (summary) Object.assign(summary, { version: detail.version, updated_at: detail.updated_at })
      return { status: 200, body: ok({ job_id: detail.job_id, status: detail.status, version: detail.version, change_log_id: nextId('change') }, 'req_preview_job_updated') }
    }
  }

  if (parts[0] === 'skills') {
    if (method === 'GET' && parts.length === 1) {
      let filtered = skills
      const keyword = requestUrl.searchParams.get('keyword')?.toLowerCase()
      const category = requestUrl.searchParams.get('category')
      const status = requestUrl.searchParams.get('status')
      if (keyword) filtered = filtered.filter((item) => `${item.skill_name} ${item.normalized_name} ${(item.aliases ?? []).join(' ')}`.toLowerCase().includes(keyword))
      if (category) filtered = filtered.filter((item) => item.category === category)
      if (status) filtered = filtered.filter((item) => item.status === status)
      return { status: 200, body: ok(pageData(filtered, requestUrl), 'req_preview_skills') }
    }
    if (method === 'POST' && parts[1] === 'merge') {
      const target = skills.find((item) => item.skill_id === body.target_skill_id)
      const merged = skills.filter((item) => body.merged_skill_ids?.includes(item.skill_id))
      if (!target || merged.length !== (body.merged_skill_ids?.length ?? 0)) return fail(404, 'SKILL_NOT_FOUND', '目标技能或待合并技能不存在')
      const migratedAliases = merged.flatMap((item) => [item.skill_name, ...(item.aliases ?? [])])
      target.aliases = [...new Set([...(target.aliases ?? []), ...migratedAliases])]
      for (const item of merged) Object.assign(item, { status: 'archived', merged_into_skill_id: target.skill_id })
      return { status: 200, body: ok({ target_skill_id: target.skill_id, merged_skill_ids: merged.map((item) => item.skill_id), migrated_alias_count: migratedAliases.length, migrated_relation_count: 0, migrated_evidence_count: 0, collapsed_relation_count: 0, status: 'succeeded' }, 'req_preview_skill_merge') }
    }
    if (method === 'POST' && parts.length === 1) {
      const item = { skill_id: nextId('skill'), skill_name: body.skill_name ?? '新技能', normalized_name: body.normalized_name ?? String(body.skill_name ?? 'new_skill').toLowerCase().replace(/\s+/g, '_'), category: body.category ?? 'other', description: body.description ?? null, aliases: body.aliases ?? [], status: 'draft', merged_into_skill_id: null }
      skills.unshift(item)
      return { status: 201, body: ok({ skill_id: item.skill_id, status: item.status }, 'req_preview_skill_created') }
    }
  }

  if (parts[0] === 'review-items') {
    if (method === 'GET' && parts.length === 1) {
      let filtered = reviews
      const resourceType = requestUrl.searchParams.get('resource_type')
      const status = requestUrl.searchParams.get('status')
      if (resourceType) filtered = filtered.filter((item) => item.resource_type === resourceType)
      if (status) filtered = filtered.filter((item) => item.status === status)
      return { status: 200, body: ok(pageData(filtered, requestUrl), 'req_preview_reviews') }
    }
    if (method === 'POST' && parts[1] && parts[3] === 'transitions') {
      if (
        body === null ||
        typeof body !== 'object' ||
        Array.isArray(body) ||
        Object.keys(body).some((field) => !reviewRequestFields.has(field)) ||
        !reviewActions.has(body.action) ||
        !reviewStatuses.has(body.expected_status) ||
        (
          body.note !== undefined &&
          body.note !== null &&
          (typeof body.note !== 'string' || !body.note.trim())
        )
      ) {
        return fail(400, 'VALIDATION_ERROR', '请求参数不合法')
      }
      if (!canRunReviewTransition(access.workspace.role, body.action)) {
        return fail(403, 'HTTP_403', '当前角色不能执行该审核状态迁移')
      }
      const item = reviews.find((entry) => entry.resource_type === parts[1] && entry.resource_id === parts[2])
      if (!item) return fail(404, 'REVIEW_ITEM_NOT_FOUND', '审核资源不存在')
      if (body.expected_status !== item.status) {
        return fail(409, 'REVIEW_STATUS_CONFLICT', '审核资源状态已变化')
      }
      const targetStatus = reviewTransitions[item.status]?.[body.action]
      if (!targetStatus) {
        return fail(409, 'REVIEW_TRANSITION_CONFLICT', '当前状态不允许执行该审核动作')
      }
      if (['reject', 'archive'].includes(body.action) && body.note == null) {
        return fail(400, 'REVIEW_NOTE_REQUIRED', '该审核动作必须填写说明')
      }
      const from = item.status
      item.status = targetStatus
      item.allowed_actions = reviewAllowedActions(item.status)
      const auditId = nextId('audit')
      audits.unshift({
        audit_id: auditId,
        actor_type: 'user',
        actor_id: access.user.user_id,
        action: `review.${body.action}`,
        resource_type: item.resource_type,
        resource_id: item.resource_id,
        before_data: { status: from },
        after_data: {
          status: item.status,
          ...(body.note ? { note: body.note.trim() } : {}),
        },
        request_id: null,
        created_at: now(),
      })
      return { status: 200, body: ok({ resource_type: item.resource_type, resource_id: item.resource_id, action: body.action, from_status: from, status: item.status, allowed_actions: item.allowed_actions, audit_id: auditId }, 'req_preview_review_transition') }
    }
  }

  if (parts[0] === 'audit-logs' && method === 'GET') {
    let filtered = audits
    const resourceType = requestUrl.searchParams.get('resource_type')
    const resourceId = requestUrl.searchParams.get('resource_id')
    if (resourceType) filtered = filtered.filter((item) => item.resource_type === resourceType)
    if (resourceId) filtered = filtered.filter((item) => item.resource_id === resourceId)
    return { status: 200, body: ok(pageData(filtered, requestUrl), 'req_preview_audit') }
  }

  if (parts[0] === 'graphs') {
    if (method === 'GET' && parts[1] === 'jobs' && parts[2]) {
      const graph = graphJob(parts[2])
      return graph ? { status: 200, body: ok(graph, 'req_preview_job_graph') } : fail(404, 'JOB_GRAPH_NOT_FOUND', '岗位图谱不存在')
    }
    if (method === 'GET' && parts[1] === 'fields' && parts[2]) {
      const graph = graphField(parts[2])
      return graph ? { status: 200, body: ok(graph, 'req_preview_field_graph') } : fail(404, 'FIELD_GRAPH_NOT_FOUND', '领域图谱不存在')
    }
    if (method === 'POST' && parts[1] === 'snapshots') {
      const snapshotId = nextId('snapshot')
      const snapshot = { snapshot_id: snapshotId, label: body.label ?? null, created_at: now(), nodes: [], edges: [], stats: { job_count: jobs.length, skill_count: skills.length, field_count: fields.length, evidence_count: 2, source_count: dataSources.length, edge_count: 6 } }
      graphSnapshots.set(snapshotId, snapshot)
      return { status: 201, body: ok({ snapshot_id: snapshotId, ...snapshot.stats, created_at: snapshot.created_at, rebuild_performed: body.rebuild === true }, 'req_preview_snapshot') }
    }
    if (method === 'GET' && parts[1] === 'snapshots' && parts[3] === 'export') {
      const snapshot = graphSnapshots.get(parts[2])
      return snapshot ? { status: 200, body: ok(snapshot, 'req_preview_snapshot_export') } : fail(404, 'GRAPH_SNAPSHOT_NOT_FOUND', '图谱快照不存在')
    }
  }

  return fail(404, 'NOT_FOUND', '本地演示接口未提供该路径')
}

function sendJson(response, statusCode, payload, headers = {}) {
  response.writeHead(statusCode, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', ...headers })
  response.end(JSON.stringify(payload))
}

function sendEmpty(response, statusCode, headers = {}) {
  response.writeHead(statusCode, { 'Cache-Control': 'no-store', ...headers })
  response.end()
}

const server = createServer(async (request, response) => {
  const requestUrl = new URL(request.url ?? '/', `http://${host}:${port}`)
  let body = {}
  try {
    if (request.method !== 'GET' && request.method !== 'HEAD') body = await readJson(request)
    const result = handleRoute(request.method ?? 'GET', requestUrl.pathname, requestUrl, body, request)
    if (result.redirect) {
      sendEmpty(response, result.status ?? 303, {
        ...result.headers,
        Location: result.redirect,
      })
    } else if (result.body === undefined) sendEmpty(response, result.status ?? 204, result.headers)
    else sendJson(response, result.status ?? 200, result.body, result.headers)
  } catch (error) {
    console.error(error)
    sendJson(response, 400, fail(400, 'PREVIEW_REQUEST_ERROR', '本地演示请求无法解析').body)
  }
})

server.listen(port, host, () => console.log(`ARTIFEX preview API running at http://${host}:${port}`))
