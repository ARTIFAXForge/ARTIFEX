import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { CreateOrganizationForm } from './CreateOrganizationForm'
import { createOrganization } from './accountApi'

vi.mock('./accountApi', async () => {
  const actual = await vi.importActual<typeof import('./accountApi')>(
    './accountApi',
  )
  return {
    ...actual,
    createOrganization: vi.fn(),
  }
})

const createdOrganization = {
  organization: {
    organization_id: 'org_1',
    name: '智造人才研究院',
    slug: 'smart-manufacturing',
    role: 'owner' as const,
    can_create_workspace: true,
    workspaces: [],
  },
}

describe('CreateOrganizationForm', () => {
  it('shows the required-field error without issuing a request', async () => {
    const user = userEvent.setup()
    render(<CreateOrganizationForm onCreated={vi.fn()} />)

    await user.click(
      screen.getByRole('button', { name: '创建组织' }),
    )

    expect(screen.getByText('请输入组织名称。')).toBeVisible()
    await waitFor(() => {
      expect(screen.getByLabelText(/组织名称/)).toHaveFocus()
    })
    expect(createOrganization).not.toHaveBeenCalled()
  })

  it('submits the trimmed backend payload and returns the created organization', async () => {
    vi.mocked(createOrganization).mockResolvedValue(createdOrganization)
    const onCreated = vi.fn()
    const user = userEvent.setup()
    render(<CreateOrganizationForm onCreated={onCreated} />)

    await user.type(screen.getByLabelText(/组织名称/), '  智造人才研究院  ')
    await user.click(
      screen.getByRole('button', { name: '创建组织' }),
    )

    await waitFor(() => {
      expect(createOrganization).toHaveBeenCalledWith(
        {
          organization_name: '智造人才研究院',
        },
        {
          idempotencyKey: expect.stringMatching(/^artifex-organization-create-/),
          signal: expect.any(AbortSignal),
        },
      )
    })
    expect(onCreated).toHaveBeenCalledWith(createdOrganization.organization)
  })

  it('suppresses duplicate submissions while the request is pending', async () => {
    let resolveRequest:
      | ((value: typeof createdOrganization) => void)
      | undefined
    const pendingRequest = new Promise<typeof createdOrganization>((resolve) => {
      resolveRequest = resolve
    })
    vi.mocked(createOrganization).mockReturnValue(pendingRequest)
    const onCreated = vi.fn()
    const user = userEvent.setup()
    const { container } = render(
      <CreateOrganizationForm onCreated={onCreated} />,
    )

    await user.type(screen.getByLabelText(/组织名称/), '智造人才研究院')
    const form = container.querySelector('form')
    expect(form).not.toBeNull()

    fireEvent.submit(form as HTMLFormElement)
    fireEvent.submit(form as HTMLFormElement)
    expect(createOrganization).toHaveBeenCalledOnce()
    expect(
      screen.getByRole('button', { name: '正在创建…' }),
    ).toBeDisabled()

    await act(async () => {
      resolveRequest?.(createdOrganization)
      await pendingRequest
    })
    expect(onCreated).toHaveBeenCalledOnce()
  })
})
