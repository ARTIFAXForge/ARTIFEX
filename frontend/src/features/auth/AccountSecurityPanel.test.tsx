import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client'
import { AccountSecurityPanel } from './AccountSecurityPanel'
import {
  authorizeSSOBinding,
  getMySSOIdentities,
  unbindMySSOIdentity,
} from './accountApi'

vi.mock('./accountApi', async () => {
  const actual = await vi.importActual<typeof import('./accountApi')>(
    './accountApi',
  )
  return {
    ...actual,
    authorizeSSOBinding: vi.fn(),
    getMySSOIdentities: vi.fn(),
    unbindMySSOIdentity: vi.fn(),
  }
})

const identities = {
  identities: [
    {
      provider: 'feishu' as const,
      display_name: '飞书',
      enabled: true,
      bound: true,
      identity: {
        display_name: 'zh***@example.com',
        bound_at: '2026-08-09T08:30:00.000Z',
      },
    },
    {
      provider: 'dingtalk' as const,
      display_name: '钉钉',
      enabled: true,
      bound: false,
      identity: null,
    },
    {
      provider: 'wechat' as const,
      display_name: '微信',
      enabled: false,
      bound: false,
      identity: null,
    },
  ],
}

let originalShowModal: PropertyDescriptor | undefined
let originalClose: PropertyDescriptor | undefined

beforeEach(() => {
  originalShowModal = Object.getOwnPropertyDescriptor(
    HTMLDialogElement.prototype,
    'showModal',
  )
  originalClose = Object.getOwnPropertyDescriptor(
    HTMLDialogElement.prototype,
    'close',
  )
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.removeAttribute('open')
      this.dispatchEvent(new Event('close'))
    },
  })
  vi.stubGlobal(
    'requestAnimationFrame',
    (callback: FrameRequestCallback) =>
      window.setTimeout(() => callback(window.performance.now()), 0),
  )
  vi.stubGlobal('cancelAnimationFrame', (handle: number) => {
    window.clearTimeout(handle)
  })
  vi.mocked(getMySSOIdentities).mockResolvedValue(identities)
})

afterEach(() => {
  vi.unstubAllGlobals()
  if (originalShowModal) {
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'showModal',
      originalShowModal,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  }
  if (originalClose) {
    Object.defineProperty(
      HTMLDialogElement.prototype,
      'close',
      originalClose,
    )
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  }
})

describe('AccountSecurityPanel', () => {
  it('loads enabled, bound, masked identity and bound time states', async () => {
    render(<AccountSecurityPanel onClose={vi.fn()} />)

    expect(
      screen.getByRole('dialog', { name: '账号与登录方式' }),
    ).toBeInTheDocument()
    expect(await screen.findByText('zh***@example.com')).toBeInTheDocument()

    const feishuRow = screen.getByText('飞书').closest('li')
    const dingtalkRow = screen.getByText('钉钉').closest('li')
    const wechatRow = screen.getByText('微信').closest('li')
    expect(feishuRow).not.toBeNull()
    expect(dingtalkRow).not.toBeNull()
    expect(wechatRow).not.toBeNull()

    expect(feishuRow?.querySelector('.account-security-panel__method-icon img')).toHaveAttribute('src', expect.stringContaining('auth-feishu'))
    expect(dingtalkRow?.querySelector('.account-security-panel__method-icon img')).toHaveAttribute('src', expect.stringContaining('auth-dingtalk'))
    const wechatIconSource = wechatRow
      ?.querySelector('.account-security-panel__method-icon img')
      ?.getAttribute('src') ?? ''
    expect(
      wechatIconSource.includes('auth-wechat') ||
      wechatIconSource.startsWith('data:image/svg+xml'),
    ).toBe(true)

    expect(within(feishuRow as HTMLElement).getByText('已绑定')).toBeVisible()
    expect(within(feishuRow as HTMLElement).getByText(/2026/)).toBeVisible()
    expect(within(dingtalkRow as HTMLElement).getByText('未绑定')).toBeVisible()
    expect(
      within(wechatRow as HTMLElement).getByText('未启用'),
    ).toBeVisible()
    expect(
      within(wechatRow as HTMLElement).getByRole('button', { name: '绑定' }),
    ).toBeDisabled()
  })

  it('reports callback success only after the identity list confirms the binding', async () => {
    render(
      <AccountSecurityPanel
        callbackVerificationProvider="feishu"
        onClose={vi.fn()}
      />,
    )

    expect(await screen.findByText('飞书账号已绑定。')).toBeVisible()
    expect(screen.getByText('操作完成')).toBeVisible()
  })

  it('rejects an unconfirmed success callback instead of trusting the query', async () => {
    render(
      <AccountSecurityPanel
        callbackVerificationProvider="dingtalk"
        onClose={vi.fn()}
      />,
    )

    expect(
      await screen.findByText('钉钉账号尚未绑定，请刷新后重试。'),
    ).toBeVisible()
    expect(screen.getByText('绑定未完成')).toBeVisible()
  })

  it('confirms unbind and explains the last-login-method conflict', async () => {
    vi.mocked(unbindMySSOIdentity).mockRejectedValue(
      new ApiRequestError(
        409,
        'CANNOT_REMOVE_LAST_LOGIN_METHOD',
        'cannot remove last login method',
      ),
    )
    const user = userEvent.setup()
    render(<AccountSecurityPanel onClose={vi.fn()} />)

    const maskedIdentity = await screen.findByText('zh***@example.com')
    const feishuRow = maskedIdentity.closest('li')
    expect(feishuRow).not.toBeNull()
    await user.click(
      within(feishuRow as HTMLElement).getByRole('button', { name: '解绑' }),
    )

    expect(await screen.findByRole('alertdialog')).toHaveTextContent(
      '确认解绑飞书',
    )
    await user.click(screen.getByRole('button', { name: '确认解绑' }))
    expect(unbindMySSOIdentity).toHaveBeenCalledOnce()
    expect(unbindMySSOIdentity).toHaveBeenCalledWith(
      'feishu',
      expect.any(AbortSignal),
    )
    expect(await screen.findByRole('alert')).toHaveTextContent(
      '这是当前账号最后一种可用登录方式',
    )
  })

  it('does not start a disabled provider authorization request', async () => {
    const user = userEvent.setup()
    render(<AccountSecurityPanel onClose={vi.fn()} />)

    const wechat = await screen.findByText('微信')
    const wechatRow = wechat.closest('li')
    expect(wechatRow).not.toBeNull()
    const bindButton = within(wechatRow as HTMLElement).getByRole('button', {
      name: '绑定',
    })
    expect(bindButton).toBeDisabled()
    await user.click(bindButton)

    await waitFor(() => {
      expect(authorizeSSOBinding).not.toHaveBeenCalled()
    })
  })
})
