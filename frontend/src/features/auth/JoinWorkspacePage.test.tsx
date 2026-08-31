import { render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { JoinWorkspacePage } from './JoinWorkspacePage'
import { previewWorkspaceInviteLink } from './api'
import { AuthContext, type AuthContextValue } from './authContext'

vi.mock('./api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api')>()),
  previewWorkspaceInviteLink: vi.fn(),
}))

function createAuthContextValue(): AuthContextValue {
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
    acceptInvitation: noop,
    joinViaInviteLink: noop,
    restartAuthentication: noop,
    switchWorkspace: noop,
    logout: noop,
    retry: noop,
  }
}

beforeEach(() => {
  window.localStorage.clear()
})

afterEach(() => {
  window.history.replaceState(null, '', '/')
  Reflect.deleteProperty(window, '__ARTIFEX_INVITE_LINK_CODE__')
})

describe('JoinWorkspacePage language', () => {
  it('renders the previewed invite-link flow in English', async () => {
    window.localStorage.setItem('artifex:language', 'en-US')
    window.history.replaceState(null, '', `/join?code=${'c'.repeat(32)}&from=wechat`)
    vi.mocked(previewWorkspaceInviteLink).mockResolvedValue({
      workspace_name: 'Job Research',
      role: 'analyst',
      expires_at: null,
    })

    render(
      <AuthContext.Provider value={createAuthContextValue()}>
        <JoinWorkspacePage />
      </AuthContext.Provider>,
    )

    expect(
      await screen.findByRole('heading', { name: 'Join workspace' }),
    ).toBeInTheDocument()
    expect(await screen.findByText(/Join “Job Research”.*Analyst/)).toBeInTheDocument()
    expect(screen.getByLabelText(/Display name/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Join workspace' })).toBeInTheDocument()
    expect(window.location.search).toBe('?from=wechat')
  })
})
