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
    workspaces: [
      {
        workspace_id: 'ws_1',
        organization_id: 'org_1',
        name: '岗位研究',
        slug: 'jobs',
        reviewer_can_run_agent: false,
        role: 'owner' as const,
      },
    ],
  },
}

describe('CreateOrganizationForm', () => {
  it('shows both required-field errors without issuing a request', async () => {
    const user = userEvent.setup()
    render(<CreateOrganizationForm onCreated={vi.fn()} />)

    await user.click(
      screen.getByRole('button', { name: '创建组织与工作区' }),
    )

    expect(screen.getByText('请输入组织名称。')).toBeVisible()
    expect(screen.getByText('请输入首个工作区名称。')).toBeVisible()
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
    await user.type(screen.getByLabelText(/首个工作区名称/), '  岗位研究  ')
    await user.click(
      screen.getByRole('button', { name: '创建组织与工作区' }),
    )

    await waitFor(() => {
      expect(createOrganization).toHaveBeenCalledWith(
        {
          organization_name: '智造人才研究院',
          workspace_name: '岗位研究',
        },
        expect.any(AbortSignal),
      )
    })
    expect(onCreated).toHaveBeenCalledWith(createdOrganization.organization)
    expect(await screen.findByRole('status')).toHaveTextContent(
      '组织“智造人才研究院”已创建。',
    )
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
    await user.type(screen.getByLabelText(/首个工作区名称/), '岗位研究')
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
