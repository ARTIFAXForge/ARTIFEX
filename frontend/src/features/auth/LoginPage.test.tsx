import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AuthContext, type AuthContextValue } from './authContext'
import { LoginPage } from './LoginPage'

function createUnavailableAuthContext(): AuthContextValue {
  const noop = () => Promise.resolve()

  return {
    status: 'unavailable',
    authMethods: null,
    user: null,
    bootstrapSession: null,
    currentWorkspace: null,
    unavailable: {
      reason: 'service',
      message: '身份服务暂时不可用。',
    },
    contextVersion: 0,
    switchingWorkspaceId: null,
    isLogoutPending: false,
    login: noop,
    completeBootstrap: noop,
    acceptInvitation: noop,
    joinViaInviteLink: noop,
    restartAuthentication: noop,
    switchWorkspace: noop,
    logout: noop,
    retry: noop,
  }
}

beforeEach(() => {
  window.sessionStorage.clear()
  window.history.replaceState(null, '', '/')
})

describe('LoginPage SSO callback recovery', () => {
  it('shows an SSO error while unavailable and clears only callback parameters', async () => {
    const safeRedirect = '/app/jobs?status=needs_review'
    const search = new URLSearchParams({
      sso_result: 'error',
      operation: 'login',
      provider: 'feishu',
      error: 'EXPIRED_SSO_STATE',
      redirect: safeRedirect,
      source: 'email',
    })
    window.history.replaceState(
      null,
      '',
      `/login?${search.toString()}#evidence`,
    )

    render(
      <AuthContext.Provider value={createUnavailableAuthContext()}>
        <LoginPage />
      </AuthContext.Provider>,
    )

    expect(screen.getByRole('alert')).toHaveTextContent(
      '第三方登录请求已过期，请重新发起。',
    )
    expect(screen.getByRole('status')).toHaveTextContent('暂时无法登录')

    await waitFor(() => {
      const nextSearch = new URLSearchParams(window.location.search)
      expect(nextSearch.get('sso_result')).toBeNull()
      expect(nextSearch.get('operation')).toBeNull()
      expect(nextSearch.get('provider')).toBeNull()
      expect(nextSearch.get('error')).toBeNull()
      expect(nextSearch.get('redirect')).toBe(safeRedirect)
      expect(nextSearch.get('source')).toBe('email')
    })
    expect(window.location.pathname).toBe('/login')
    expect(window.location.hash).toBe('#evidence')
  })

  it('offers an explicit retry when login methods have not loaded', async () => {
    const retry = vi.fn().mockResolvedValue(undefined)
    const context: AuthContextValue = {
      ...createUnavailableAuthContext(),
      status: 'unauthenticated',
      unavailable: null,
      retry,
    }
    const user = userEvent.setup()

    render(
      <AuthContext.Provider value={context}>
        <LoginPage />
      </AuthContext.Provider>,
    )

    expect(screen.getByText('登录方式尚未就绪')).toBeVisible()
    await user.click(screen.getByRole('button', { name: '重新检查' }))
    expect(retry).toHaveBeenCalledOnce()
  })

  it('explains an empty login-method configuration instead of showing a blank form', async () => {
    const retry = vi.fn().mockResolvedValue(undefined)
    const context: AuthContextValue = {
      ...createUnavailableAuthContext(),
      status: 'unauthenticated',
      authMethods: { methods: [] },
      unavailable: null,
      retry,
    }
    const user = userEvent.setup()

    render(
      <AuthContext.Provider value={context}>
        <LoginPage />
      </AuthContext.Provider>,
    )

    expect(screen.getByText('当前环境未启用登录方式')).toBeVisible()
    expect(
      screen.getByText('请联系系统管理员启用至少一种登录方式。'),
    ).toBeVisible()
    expect(screen.queryByRole('button', { name: '登录' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '重新检查' }))
    expect(retry).toHaveBeenCalledOnce()
  })

  it('renders the original provider brands from bundled assets', () => {
    const context: AuthContextValue = {
      ...createUnavailableAuthContext(),
      status: 'unauthenticated',
      authMethods: {
        methods: [
          { id: 'wechat', type: 'sso', display_name: '微信' },
          { id: 'feishu', type: 'sso', display_name: '飞书' },
          { id: 'dingtalk', type: 'sso', display_name: '钉钉' },
        ],
      },
      unavailable: null,
    }

    render(
      <AuthContext.Provider value={context}>
        <LoginPage />
      </AuthContext.Provider>,
    )

    expect(
      screen.queryByLabelText('ARTIFEX 品牌短片预留区域'),
    ).not.toBeInTheDocument()
    const iconSources = [
      ['微信', 'auth-wechat.svg'],
      ['飞书', 'auth-feishu.svg'],
      ['钉钉', 'auth-dingtalk.svg'],
    ].map(([label, assetName]) => {
      const icon = screen.getByRole('button', { name: label }).querySelector('img')
      const source = icon?.getAttribute('src') ?? ''

      if (source.startsWith('data:')) {
        expect(source).toMatch(/^data:image\/svg\+xml/)
      } else {
        expect(source).toContain(assetName)
      }
      expect(source).not.toMatch(/^https?:\/\//)
      return source
    })

    expect(new Set(iconSources).size).toBe(3)
  })
})
