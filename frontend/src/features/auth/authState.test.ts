import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import type { AuthMethods, CurrentUser } from './api.ts'
import {
  AUTH_CSRF_STORAGE_KEY,
  AUTH_SSO_REDIRECT_MAX_AGE_MS,
  AUTH_WORKSPACE_STORAGE_KEY,
  buildLoginHref,
  clearSSOCallbackParameters,
  clearSessionMetadata,
  consumePendingSSORedirect,
  getSSOLoginFeedback,
  isSuccessfulSSOLogin,
  normalizeCsrfToken,
  readCookieValue,
  readSessionMetadata,
  resolveAuthRestoreDecision,
  resolveSafeAppRedirect,
  resolveSSOAuthorizationUrl,
  selectAccessibleWorkspace,
  writeCsrfToken,
  writePendingSSORedirect,
  writeWorkspacePreference,
} from './authState.ts'

function memoryStorage() {
  const values = new Map<string, string>()
  return {
    getItem(key: string) {
      return values.get(key) ?? null
    },
    setItem(key: string, value: string) {
      values.set(key, value)
    },
    removeItem(key: string) {
      values.delete(key)
    },
  }
}

const user: CurrentUser = {
  auth_kind: 'session',
  user_id: 'user_1',
  email: 'owner@example.com',
  display_name: 'Owner',
  avatar_url: null,
  bootstrap_restricted: false,
  workspaces: [
    {
      organization_id: 'org_1',
      organization_name: 'ARTIFEX',
      workspace_id: 'ws_1',
      workspace_name: '岗位研究',
      role: 'owner',
      reviewer_can_run_agent: false,
    },
    {
      organization_id: 'org_1',
      organization_name: 'ARTIFEX',
      workspace_id: 'ws_2',
      workspace_name: '技能治理',
      role: 'reviewer',
      reviewer_can_run_agent: true,
    },
  ],
}

describe('auth redirect helpers', () => {
  it('keeps an internal workbench destination including query and hash', () => {
    assert.equal(
      resolveSafeAppRedirect(
        '?redirect=%2Fapp%2Fjobs%3Fjob_id%3Djob_1%23detail',
        'https://artifex.test',
      ),
      '/app/jobs?job_id=job_1#detail',
    )
  })

  it('keeps the protected Agent test console destination', () => {
    assert.equal(
      resolveSafeAppRedirect(
        '?redirect=%2Fagent-test',
        'https://artifex.test',
      ),
      '/agent-test',
    )
    assert.equal(
      buildLoginHref('/agent-test'),
      '/login?redirect=%2Fagent-test',
    )
  })

  it('rejects external, protocol-relative and backslash redirects', () => {
    for (const redirect of [
      'https://evil.test/app',
      '//evil.test/app',
      '/\\evil.test/app',
      '/not-the-workbench',
    ]) {
      assert.equal(
        resolveSafeAppRedirect(
          `?redirect=${encodeURIComponent(redirect)}`,
          'https://artifex.test',
        ),
        '/app',
      )
    }
  })

  it('encodes the protected destination on the login URL', () => {
    assert.equal(
      buildLoginHref('/app/resources/jobs?status=draft'),
      '/login?redirect=%2Fapp%2Fresources%2Fjobs%3Fstatus%3Ddraft',
    )
  })

  it('keeps a protected destination across a successful SSO round trip', () => {
    const storage = memoryStorage()
    writePendingSSORedirect(
      storage,
      '/app/jobs?job_id=job_1',
      'https://artifex.test',
      1_000,
    )

    assert.equal(
      consumePendingSSORedirect(
        storage,
        'https://artifex.test',
        2_000,
      ),
      '/app/jobs?job_id=job_1',
    )
    assert.equal(
      consumePendingSSORedirect(
        storage,
        'https://artifex.test',
        2_001,
      ),
      null,
    )
  })

  it('rejects expired SSO redirects and recognizes only login success', () => {
    const storage = memoryStorage()
    writePendingSSORedirect(storage, '/app/jobs', 'https://artifex.test', 1_000)

    assert.equal(
      consumePendingSSORedirect(
        storage,
        'https://artifex.test',
        1_000 + AUTH_SSO_REDIRECT_MAX_AGE_MS + 1,
      ),
      null,
    )
    assert.equal(
      isSuccessfulSSOLogin(
        '?sso_result=success&operation=login&provider=wechat',
      ),
      true,
    )
    assert.equal(
      isSuccessfulSSOLogin('?sso_result=success&operation=bind'),
      false,
    )
  })

  it('maps callback codes to concise login feedback', () => {
    assert.deepEqual(
      getSSOLoginFeedback(
        '?sso_result=error&error=EXPIRED_SSO_STATE',
      ),
      {
        tone: 'error',
        message: '第三方登录请求已过期，请重新发起。',
      },
    )
    assert.equal(getSSOLoginFeedback('?provider=wechat'), null)
  })

  it('follows the English language preference for SSO feedback and guard errors', () => {
    const previousWindow = Reflect.get(globalThis, 'window')
    Object.defineProperty(globalThis, 'window', {
      configurable: true,
      value: { localStorage: { getItem: () => 'en-US' } },
    })
    try {
      assert.deepEqual(
        getSSOLoginFeedback('?sso_result=error&error=EXPIRED_SSO_STATE'),
        {
          tone: 'error',
          message: 'The third-party sign-in request has expired. Start again.',
        },
      )
      assert.deepEqual(
        getSSOLoginFeedback('?sso_result=success&operation=login'),
        {
          tone: 'error',
          message:
            'Third-party authorization completed, but the sign-in session could not be restored. Sign in again.',
        },
      )
    } finally {
      if (previousWindow === undefined) Reflect.deleteProperty(globalThis, 'window')
      else Object.defineProperty(globalThis, 'window', { configurable: true, value: previousWindow })
    }
  })

  it('clears one-time SSO callback parameters and preserves other state', () => {
    assert.equal(
      clearSSOCallbackParameters(
        '?redirect=%2Fapp%2Fjobs&sso_result=error&operation=login&provider=wechat&error=INVALID_SSO_STATE&source=notification',
      ),
      '?redirect=%2Fapp%2Fjobs&source=notification',
    )
    assert.equal(
      clearSSOCallbackParameters(
        '?sso_result=success&operation=login&provider=feishu',
        '/app/jobs?status=needs_review',
      ),
      '?redirect=%2Fapp%2Fjobs%3Fstatus%3Dneeds_review',
    )
  })

  it('accepts only matching HTTP authorization results', () => {
    const authorization = {
      provider: 'wechat' as const,
      operation: 'login' as const,
      authorization_url: 'https://open.weixin.qq.com/connect/qrconnect',
      expires_at: '2026-08-10T12:00:00Z',
    }

    assert.equal(
      resolveSSOAuthorizationUrl(
        authorization,
        'wechat',
        'https://artifex.test',
        Date.parse('2026-08-10T11:59:00Z'),
      ),
      authorization.authorization_url,
    )
    assert.throws(
      () =>
        resolveSSOAuthorizationUrl(
          authorization,
          'wechat',
          'https://artifex.test',
          Date.parse('2026-08-10T12:00:00Z'),
        ),
      /已经过期/,
    )
    assert.throws(
      () =>
        resolveSSOAuthorizationUrl(
          { ...authorization, expires_at: 'not-a-date' },
          'wechat',
          'https://artifex.test',
          Date.parse('2026-08-10T11:59:00Z'),
        ),
      /已经过期/,
    )
    assert.throws(() =>
      resolveSSOAuthorizationUrl(authorization, 'feishu'),
    )
    assert.throws(() =>
      resolveSSOAuthorizationUrl(
        { ...authorization, authorization_url: 'javascript:alert(1)' },
        'wechat',
      ),
    )
    assert.throws(() =>
      resolveSSOAuthorizationUrl(
        { ...authorization, authorization_url: 'https://evil.test/login' },
        'wechat',
      ),
    )
    assert.throws(() =>
      resolveSSOAuthorizationUrl(
        {
          ...authorization,
          authorization_url: 'http://open.weixin.qq.com/connect/qrconnect',
        },
        'wechat',
      ),
    )
    assert.throws(() =>
      resolveSSOAuthorizationUrl(
        {
          ...authorization,
          authorization_url:
            'https://user:secret@open.weixin.qq.com/connect/qrconnect',
        },
        'wechat',
      ),
    )
    assert.throws(() =>
      resolveSSOAuthorizationUrl(
        {
          ...authorization,
          authorization_url:
            'https://open.weixin.qq.com:8443/connect/qrconnect',
        },
        'wechat',
      ),
    )
  })
})

describe('auth session metadata', () => {
  it('normalizes usable CSRF tokens and rejects empty values', () => {
    assert.equal(normalizeCsrfToken('  csrf_1  '), 'csrf_1')
    assert.equal(normalizeCsrfToken('   '), null)
    assert.equal(normalizeCsrfToken(null), null)
  })

  it('reads the readable CSRF cookie written by an SSO callback', () => {
    assert.equal(
      readCookieValue(
        'theme=warm; artifex_csrf=csrf%5Ffrom%5Fcallback; locale=zh-CN',
        'artifex_csrf',
      ),
      'csrf_from_callback',
    )
    assert.equal(readCookieValue('theme=warm', 'artifex_csrf'), null)
  })

  it('validates a preferred workspace against /auth/me data', () => {
    assert.equal(selectAccessibleWorkspace(user, 'ws_2')?.workspace_id, 'ws_2')
    assert.equal(selectAccessibleWorkspace(user, 'ws_unknown')?.workspace_id, 'ws_1')
    assert.equal(
      selectAccessibleWorkspace({ ...user, workspaces: [] }, 'ws_1'),
      null,
    )
  })

  it('stores only CSRF and a workspace preference, then clears both', () => {
    const storage = memoryStorage()
    writeCsrfToken(storage, 'csrf_1')
    writeWorkspacePreference(storage, 'ws_2')

    assert.deepEqual(readSessionMetadata(storage), {
      csrfToken: 'csrf_1',
      workspaceId: 'ws_2',
    })
    assert.equal(storage.getItem(AUTH_CSRF_STORAGE_KEY), 'csrf_1')
    assert.equal(storage.getItem(AUTH_WORKSPACE_STORAGE_KEY), 'ws_2')
    assert.equal(storage.getItem('artifex_session'), null)

    clearSessionMetadata(storage)
    assert.deepEqual(readSessionMetadata(storage), {
      csrfToken: null,
      workspaceId: null,
    })
  })
})

describe('auth restore decisions', () => {
  const passwordMethods: AuthMethods = {
    methods: [{ id: 'password', type: 'local', display_name: '密码登录' }],
  }
  const fulfilledUser = {
    status: 'fulfilled' as const,
    value: user,
  }

  it('restores a valid session even when methods fail or are empty', () => {
    assert.deepEqual(
      resolveAuthRestoreDecision(
        { status: 'rejected', reason: new Error('methods unavailable') },
        fulfilledUser,
      ),
      { type: 'authenticated', user },
    )
    assert.deepEqual(
      resolveAuthRestoreDecision(
        { status: 'fulfilled', value: { methods: [] } },
        fulfilledUser,
      ),
      { type: 'authenticated', user },
    )
  })

  it('uses methods only after the server rejects the current session', () => {
    const unauthorizedUser = {
      status: 'rejected' as const,
      reason: { status: 401 },
    }

    assert.deepEqual(
      resolveAuthRestoreDecision(
        { status: 'fulfilled', value: passwordMethods },
        unauthorizedUser,
      ),
      { type: 'unauthenticated' },
    )
    assert.deepEqual(
      resolveAuthRestoreDecision(
        { status: 'fulfilled', value: { methods: [] } },
        unauthorizedUser,
      ),
      { type: 'not-enabled' },
    )
    assert.deepEqual(
      resolveAuthRestoreDecision(
        { status: 'rejected', reason: new Error('methods unavailable') },
        unauthorizedUser,
      ),
      {
        type: 'unavailable',
        error: new Error('methods unavailable'),
        clearSession: true,
      },
    )
  })

  it('keeps non-401 session failures recoverable', () => {
    const networkError = { status: 0 }
    assert.deepEqual(
      resolveAuthRestoreDecision(
        { status: 'fulfilled', value: passwordMethods },
        { status: 'rejected', reason: networkError },
      ),
      {
        type: 'unavailable',
        error: networkError,
        clearSession: false,
      },
    )
  })
})
