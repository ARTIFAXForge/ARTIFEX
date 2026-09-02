import { useState } from 'react'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiRequestError, apiRequest } from '../../api/client'
import {
  getAuthMethods,
  getCurrentUser,
  loginWithPassword,
  logoutCurrentSession,
  type AuthMethods,
  type CurrentUser,
  type SessionData,
} from './api'
import { AuthProvider } from './AuthProvider'
import { useAuth } from './authContext'

vi.mock('./api', async () => {
  const actual = await vi.importActual<typeof import('./api')>('./api')
  return {
    ...actual,
    getAuthMethods: vi.fn(),
    getCurrentUser: vi.fn(),
    loginWithPassword: vi.fn(),
    logoutCurrentSession: vi.fn(),
  }
})

const mockedGetAuthMethods = vi.mocked(getAuthMethods)
const mockedGetCurrentUser = vi.mocked(getCurrentUser)
const mockedLoginWithPassword = vi.mocked(loginWithPassword)
const mockedLogoutCurrentSession = vi.mocked(logoutCurrentSession)

function createDeferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((nextResolve) => {
    resolve = nextResolve
  })

  return { promise, resolve }
}

const passwordMethods: AuthMethods = {
  methods: [
    {
      id: 'password',
      type: 'local',
      display_name: 'Password',
    },
  ],
}

const currentUser: CurrentUser = {
  auth_kind: 'session',
  user_id: 'user-1',
  email: 'owner@example.com',
  display_name: 'Owner',
  avatar_url: null,
  bootstrap_restricted: false,
  workspaces: [
    {
      organization_id: 'organization-1',
      organization_name: 'ARTIFEX',
      workspace_id: 'workspace-1',
      workspace_name: 'Operations',
      role: 'owner',
      reviewer_can_run_agent: false,
    },
  ],
}

const issuedSession: SessionData = {
  user_id: currentUser.user_id,
  email: currentUser.email,
  display_name: currentUser.display_name,
  csrf_token: 'issued-csrf-token',
  expires_at: '2026-08-11T00:00:00Z',
  requires_bootstrap_completion: false,
}

function AuthProbe() {
  const auth = useAuth()
  const [loginOutcome, setLoginOutcome] = useState('idle')

  async function login() {
    try {
      await auth.login({
        email: 'owner@example.com',
        password: 'correct-password',
      })
      setLoginOutcome('resolved')
    } catch {
      setLoginOutcome('rejected')
    }
  }

  return (
    <>
      <output aria-label="Authentication status">{auth.status}</output>
      <output aria-label="Unavailable reason">
        {auth.unavailable?.reason ?? 'none'}
      </output>
      <output aria-label="Current user">
        {auth.user?.user_id ?? 'none'}
      </output>
      <output aria-label="Current workspace">
        {auth.currentWorkspace?.workspace_id ?? 'none'}
      </output>
      <output aria-label="Login outcome">{loginOutcome}</output>
      <button type="button" onClick={login}>
        Sign in through context
      </button>
      <button type="button" onClick={() => void auth.logout()}>
        Sign out through context
      </button>
      <button type="button" onClick={() => void auth.switchWorkspace('workspace-2')}>
        Switch to newly created workspace
      </button>
    </>
  )
}

function renderProvider() {
  return render(
    <AuthProvider>
      <AuthProbe />
    </AuthProvider>,
  )
}

async function expectStatus(status: string) {
  await waitFor(() =>
    expect(screen.getByLabelText('Authentication status')).toHaveTextContent(
      status,
    ),
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  window.sessionStorage.clear()
  document.cookie = 'artifex_csrf=; Max-Age=0; Path=/'
  window.history.replaceState(null, '', '/')
})

describe('AuthProvider session restoration', () => {
  it('restores a valid current user when authentication methods fail', async () => {
    document.cookie = 'artifex_csrf=restored-csrf-token; Path=/'
    mockedGetAuthMethods.mockRejectedValue(
      new ApiRequestError(0, 'NETWORK_ERROR', 'methods unavailable'),
    )
    mockedGetCurrentUser.mockResolvedValue(currentUser)

    renderProvider()

    await expectStatus('authenticated')
    expect(screen.getByLabelText('Current user')).toHaveTextContent('user-1')
    expect(screen.getByLabelText('Unavailable reason')).toHaveTextContent(
      'none',
    )
  })

  it('reports an authenticated user without CSRF as recoverable', async () => {
    mockedGetAuthMethods.mockResolvedValue(passwordMethods)
    mockedGetCurrentUser.mockResolvedValue(currentUser)

    renderProvider()

    await expectStatus('unavailable')
    expect(screen.getByLabelText('Unavailable reason')).toHaveTextContent(
      'csrf-missing',
    )
    expect(screen.getByLabelText('Current user')).toHaveTextContent('none')
  })

  it('restores a constrained development identity without CSRF', async () => {
    mockedGetAuthMethods.mockResolvedValue(passwordMethods)
    mockedGetCurrentUser.mockResolvedValue({
      ...currentUser,
      auth_kind: 'development',
      user_id: 'dev:local',
      email: null,
    })

    renderProvider()

    await expectStatus('authenticated')
    expect(screen.getByLabelText('Current user')).toHaveTextContent('dev:local')
    expect(screen.getByLabelText('Unavailable reason')).toHaveTextContent(
      'none',
    )
  })

  it('does not restore an authenticated user after another request returns 401', async () => {
    const authMethodsResult = createDeferred<AuthMethods>()
    const currentUserResult = createDeferred<CurrentUser>()
    let restoreSignal: AbortSignal | undefined
    mockedGetAuthMethods.mockImplementation((signal) => {
      restoreSignal = signal
      return authMethodsResult.promise
    })
    mockedGetCurrentUser.mockReturnValue(currentUserResult.promise)
    const originalFetch = globalThis.fetch
    globalThis.fetch = vi.fn(async () =>
      new Response(
        JSON.stringify({
          success: false,
          data: null,
          error: { code: 'AUTH_REQUIRED', message: 'Authentication required' },
          meta: { request_id: 'req_401', timestamp: '2026-08-11T00:00:00Z' },
        }),
        {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        },
      ),
    ) as typeof fetch

    try {
      renderProvider()
      await waitFor(() => expect(restoreSignal).toBeDefined())

      await expect(apiRequest('/jobs')).rejects.toBeInstanceOf(ApiRequestError)
      await expectStatus('unauthenticated')
      expect(restoreSignal?.aborted).toBe(true)

      await act(async () => {
        authMethodsResult.resolve(passwordMethods)
        currentUserResult.resolve(currentUser)
        await Promise.all([authMethodsResult.promise, currentUserResult.promise])
      })

      expect(screen.getByLabelText('Authentication status')).toHaveTextContent(
        'unauthenticated',
      )
      expect(screen.getByLabelText('Current user')).toHaveTextContent('none')
    } finally {
      globalThis.fetch = originalFetch
    }
  })

  it('does not restore an authenticated user after logout completes', async () => {
    const authMethodsResult = createDeferred<AuthMethods>()
    const currentUserResult = createDeferred<CurrentUser>()
    let restoreSignal: AbortSignal | undefined
    mockedGetAuthMethods.mockImplementation((signal) => {
      restoreSignal = signal
      return authMethodsResult.promise
    })
    mockedGetCurrentUser.mockReturnValue(currentUserResult.promise)
    mockedLogoutCurrentSession.mockResolvedValue(undefined)
    const user = userEvent.setup()

    renderProvider()
    await waitFor(() => expect(restoreSignal).toBeDefined())

    await user.click(
      screen.getByRole('button', { name: 'Sign out through context' }),
    )
    await expectStatus('unauthenticated')
    expect(restoreSignal?.aborted).toBe(true)

    await act(async () => {
      authMethodsResult.resolve(passwordMethods)
      currentUserResult.resolve(currentUser)
      await Promise.all([authMethodsResult.promise, currentUserResult.promise])
    })

    expect(screen.getByLabelText('Authentication status')).toHaveTextContent(
      'unauthenticated',
    )
    expect(screen.getByLabelText('Current user')).toHaveTextContent('none')
  })

  it('refreshes /auth/me before entering a newly created workspace missing from the stale snapshot', async () => {
    document.cookie = 'artifex_csrf=restored-csrf-token; Path=/'
    mockedGetAuthMethods.mockResolvedValue(passwordMethods)
    mockedGetCurrentUser
      .mockResolvedValueOnce(currentUser)
      .mockResolvedValueOnce({
        ...currentUser,
        workspaces: [
          ...currentUser.workspaces,
          {
            organization_id: 'organization-1',
            organization_name: 'ARTIFEX',
            workspace_id: 'workspace-2',
            workspace_name: 'Research',
            role: 'owner',
            reviewer_can_run_agent: false,
          },
        ],
      })

    renderProvider()
    await expectStatus('authenticated')
    expect(screen.getByLabelText('Current workspace')).toHaveTextContent('workspace-1')

    await userEvent.click(screen.getByRole('button', { name: 'Switch to newly created workspace' }))

    await waitFor(() => {
      expect(screen.getByLabelText('Current workspace')).toHaveTextContent('workspace-2')
    })
    expect(mockedGetCurrentUser).toHaveBeenCalledTimes(2)
  })
})

describe('AuthProvider issued sessions', () => {
  it.each([
    [
      'network failure',
      () => new ApiRequestError(0, 'NETWORK_ERROR', 'network unavailable'),
    ],
    [
      'unauthorized response',
      () => new ApiRequestError(401, 'UNAUTHORIZED', 'session not restored'),
    ],
  ])(
    'keeps a successful password login recoverable after a %s from /auth/me',
    async (_caseName, createHydrationError) => {
      mockedGetAuthMethods.mockResolvedValue(passwordMethods)
      mockedGetCurrentUser
        .mockRejectedValueOnce(
          new ApiRequestError(401, 'UNAUTHORIZED', 'no existing session'),
        )
        .mockRejectedValueOnce(createHydrationError())
      mockedLoginWithPassword.mockResolvedValue(issuedSession)
      const user = userEvent.setup()

      renderProvider()
      await expectStatus('unauthenticated')

      await user.click(
        screen.getByRole('button', { name: 'Sign in through context' }),
      )

      await expectStatus('unavailable')
      expect(screen.getByLabelText('Unavailable reason')).toHaveTextContent(
        'session-recovery',
      )
      expect(screen.getByLabelText('Login outcome')).toHaveTextContent(
        'resolved',
      )
      expect(mockedLoginWithPassword).toHaveBeenCalledOnce()
      expect(mockedGetCurrentUser).toHaveBeenCalledTimes(2)
    },
  )

  it('does not hydrate a newly issued session without CSRF', async () => {
    mockedGetAuthMethods.mockResolvedValue(passwordMethods)
    mockedGetCurrentUser.mockRejectedValueOnce(
      new ApiRequestError(401, 'UNAUTHORIZED', 'no existing session'),
    )
    mockedLoginWithPassword.mockResolvedValue({
      ...issuedSession,
      csrf_token: '   ',
    })
    const user = userEvent.setup()

    renderProvider()
    await expectStatus('unauthenticated')

    await user.click(
      screen.getByRole('button', { name: 'Sign in through context' }),
    )

    await expectStatus('unavailable')
    expect(screen.getByLabelText('Unavailable reason')).toHaveTextContent(
      'csrf-missing',
    )
    expect(screen.getByLabelText('Login outcome')).toHaveTextContent('resolved')
    expect(mockedGetCurrentUser).toHaveBeenCalledOnce()
  })
})
