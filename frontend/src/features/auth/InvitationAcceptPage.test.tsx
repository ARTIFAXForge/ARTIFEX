import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiRequestError } from '../../api/client'
import { InvitationAcceptPage } from './InvitationAcceptPage'
import { AuthContext, type AuthContextValue } from './authContext'
import { INVITATION_TOKEN_MIN_LENGTH } from './invitationValidation'

const VALID_TOKEN = 't'.repeat(INVITATION_TOKEN_MIN_LENGTH)
const VALID_PASSWORD = 'a-secure-password'

function createAuthContextValue(
  acceptInvitation: AuthContextValue['acceptInvitation'],
): AuthContextValue {
  const noop = () => Promise.resolve()

  return {
    status: 'unauthenticated',
    authMethods: null,
    user: null,
    bootstrapSession: null,
    currentWorkspace: null,
    unavailable: null,
    contextVersion: 0,
    switchingWorkspaceId: null,
    isLogoutPending: false,
    login: noop,
    completeBootstrap: noop,
    acceptInvitation,
    joinViaInviteLink: noop,
    restartAuthentication: noop,
    switchWorkspace: noop,
    logout: noop,
    retry: noop,
  }
}

function renderInvitationPage(
  acceptInvitation: AuthContextValue['acceptInvitation'],
  onAccepted?: () => void,
) {
  return render(
    <AuthContext.Provider value={createAuthContextValue(acceptInvitation)}>
      <InvitationAcceptPage onAccepted={onAccepted} />
    </AuthContext.Provider>,
  )
}

async function completeValidForm(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText(/显示名称/), '  受邀成员  ')
  await user.type(screen.getByLabelText(/^密码/), VALID_PASSWORD)
  await user.type(screen.getByLabelText(/确认密码/), VALID_PASSWORD)
}

beforeEach(() => {
  window.localStorage.clear()
  vi.stubGlobal(
    'requestAnimationFrame',
    (callback: FrameRequestCallback) =>
      window.setTimeout(() => callback(window.performance.now()), 0),
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
  Reflect.deleteProperty(window, '__ARTIFEX_INVITATION_TOKEN__')
  window.history.replaceState(null, '', '/')
})

describe('InvitationAcceptPage', () => {
  it('复用登录页单栏布局且不渲染右侧媒体区', () => {
    window.history.replaceState(
      null,
      '',
      `/accept-invitation?token=${VALID_TOKEN}`,
    )

    const { container } = renderInvitationPage(
      vi.fn<AuthContextValue['acceptInvitation']>(),
    )

    expect(container.querySelector('main')).toHaveClass('login-page--default')
    expect(container.querySelector('.login-surface')).toHaveClass(
      'login-surface--default',
    )
    expect(
      screen.queryByLabelText('ARTIFEX 品牌短片预留区域'),
    ).not.toBeInTheDocument()
    expect(container.querySelector('[data-video-slot]')).not.toBeInTheDocument()
  })

  it('renders the public acceptance flow in English when selected', () => {
    window.localStorage.setItem('artifex:language', 'en-US')
    window.history.replaceState(null, '', '/accept-invitation?token=too-short')

    renderInvitationPage(vi.fn<AuthContextValue['acceptInvitation']>())

    expect(
      screen.getByRole('heading', { name: 'Accept workspace invitation' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent(
      'This invitation cannot be used',
    )
    expect(screen.getByRole('link', { name: 'Back to sign in' })).toBeInTheDocument()
  })

  it('clears the token from the address bar but retains it for submission', async () => {
    const acceptInvitation = vi
      .fn<AuthContextValue['acceptInvitation']>()
      .mockResolvedValue(undefined)
    const user = userEvent.setup()
    window.history.replaceState(
      null,
      '',
      `/auth/invitations/accept?source=email&token=${VALID_TOKEN}#join`,
    )

    renderInvitationPage(acceptInvitation)

    expect(window.location.pathname).toBe('/auth/invitations/accept')
    expect(window.location.search).toBe('?source=email')
    expect(window.location.hash).toBe('#join')

    await completeValidForm(user)
    await user.click(
      screen.getByRole('button', { name: '接受邀请并进入工作台' }),
    )

    expect(acceptInvitation).toHaveBeenCalledOnce()
    expect(acceptInvitation).toHaveBeenCalledWith({
      token: VALID_TOKEN,
      password: VALID_PASSWORD,
      display_name: '受邀成员',
    })
  })

  it('uses the token captured before the application mounts and then clears memory', async () => {
    const acceptInvitation = vi
      .fn<AuthContextValue['acceptInvitation']>()
      .mockResolvedValue(undefined)
    const onAccepted = vi.fn()
    const user = userEvent.setup()
    Object.defineProperty(window, '__ARTIFEX_INVITATION_TOKEN__', {
      configurable: true,
      value: VALID_TOKEN,
    })
    window.history.replaceState(null, '', '/accept-invitation?source=email')

    renderInvitationPage(acceptInvitation, onAccepted)
    expect(window.__ARTIFEX_INVITATION_TOKEN__).toBeUndefined()

    await completeValidForm(user)
    await user.click(
      screen.getByRole('button', { name: '接受邀请并进入工作台' }),
    )

    expect(acceptInvitation).toHaveBeenCalledWith({
      token: VALID_TOKEN,
      password: VALID_PASSWORD,
      display_name: '受邀成员',
    })
    expect(onAccepted).toHaveBeenCalledOnce()
  })

  it.each([
    ['没有 token', '/auth/invitations/accept'],
    ['token 太短', '/auth/invitations/accept?token=too-short'],
  ])('%s 时显示无效状态且不渲染表单', (_caseName, href) => {
    const acceptInvitation = vi.fn<AuthContextValue['acceptInvitation']>()
    window.history.replaceState(null, '', href)

    renderInvitationPage(acceptInvitation)

    expect(screen.getByRole('alert')).toHaveTextContent('无法使用此邀请')
    expect(screen.getByRole('alert')).toHaveTextContent(
      '邀请链接无效，请向管理员获取新的邀请。',
    )
    expect(screen.queryByLabelText(/显示名称/)).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: '接受邀请并进入工作台' }),
    ).not.toBeInTheDocument()
  })

  it('shows field errors and focuses the first invalid field', async () => {
    const acceptInvitation = vi.fn<AuthContextValue['acceptInvitation']>()
    const user = userEvent.setup()
    window.history.replaceState(
      null,
      '',
      `/auth/invitations/accept?token=${VALID_TOKEN}`,
    )
    renderInvitationPage(acceptInvitation)

    await user.click(
      screen.getByRole('button', { name: '接受邀请并进入工作台' }),
    )

    expect(screen.getByText('请输入显示名称。')).toBeInTheDocument()
    expect(screen.getByText('请输入密码。')).toBeInTheDocument()
    expect(screen.getByText('请再次输入密码。')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByLabelText(/显示名称/)).toHaveFocus())
    expect(acceptInvitation).not.toHaveBeenCalled()
  })

  it('submits valid input only once while the request is pending', async () => {
    let resolveRequest: (() => void) | undefined
    const pendingRequest = new Promise<void>((resolve) => {
      resolveRequest = resolve
    })
    const acceptInvitation = vi
      .fn<AuthContextValue['acceptInvitation']>()
      .mockReturnValue(pendingRequest)
    const user = userEvent.setup()
    window.history.replaceState(
      null,
      '',
      `/auth/invitations/accept?token=${VALID_TOKEN}`,
    )
    const { container } = renderInvitationPage(acceptInvitation)
    await completeValidForm(user)

    const form = container.querySelector('form')
    expect(form).not.toBeNull()
    fireEvent.submit(form as HTMLFormElement)
    fireEvent.submit(form as HTMLFormElement)

    expect(acceptInvitation).toHaveBeenCalledOnce()
    expect(
      screen.getByRole('button', { name: '正在加入工作区…' }),
    ).toBeDisabled()

    await act(async () => {
      resolveRequest?.()
      await pendingRequest
    })
  })

  it('shows the explicit Chinese message returned for a 410 response', async () => {
    const acceptInvitation = vi
      .fn<AuthContextValue['acceptInvitation']>()
      .mockRejectedValue(
        new ApiRequestError(410, 'INVITATION_GONE', 'invitation expired'),
      )
    const user = userEvent.setup()
    window.history.replaceState(
      null,
      '',
      `/auth/invitations/accept?token=${VALID_TOKEN}`,
    )
    renderInvitationPage(acceptInvitation)
    await completeValidForm(user)

    await user.click(
      screen.getByRole('button', { name: '接受邀请并进入工作台' }),
    )

    const error = await screen.findByRole('alert')
    expect(error).toHaveTextContent(
      '邀请链接无效或已过期，请向管理员获取新的邀请。',
    )
    await waitFor(() => expect(error).toHaveFocus())
  })
})
