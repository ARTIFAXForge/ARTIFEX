import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiRequestError } from '../../api/client'
import type { WorkspaceAccessItem } from '../auth/api'
import { CreateWorkspaceDrawer } from './CreateWorkspaceDrawer'
import { createWorkspace, getOrganizations } from './api'
import { OrganizationWorkspaceSwitcher } from './OrganizationWorkspaceSwitcher'

vi.mock('./api', () => ({
  createWorkspace: vi.fn(),
  getOrganizations: vi.fn(),
}))

const showModalDescriptor = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const closeDescriptor = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')

beforeAll(() => {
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
    },
  })
})

afterAll(() => {
  if (showModalDescriptor) {
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', showModalDescriptor)
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  }
  if (closeDescriptor) {
    Object.defineProperty(HTMLDialogElement.prototype, 'close', closeDescriptor)
  } else {
    Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  }
})

const currentWorkspace: WorkspaceAccessItem = {
  organization_id: 'org_1',
  organization_name: 'ARTIFEX',
  workspace_id: 'ws_1',
  workspace_name: '岗位研究',
  role: 'owner',
  reviewer_can_run_agent: false,
}

beforeEach(() => {
  window.localStorage.clear()
  vi.mocked(createWorkspace).mockReset()
  vi.mocked(getOrganizations).mockReset()
  vi.mocked(getOrganizations).mockResolvedValue([
    {
      organization_id: 'org_1',
      name: 'ARTIFEX',
      slug: 'artifex',
      role: 'owner',
      can_create_workspace: true,
      workspaces: [
        {
          workspace_id: 'ws_1',
          organization_id: 'org_1',
          name: '岗位研究',
          slug: 'jobs',
          role: 'owner',
          reviewer_can_run_agent: false,
        },
        {
          workspace_id: 'ws_2',
          organization_id: 'org_1',
          name: '校园招聘',
          slug: 'campus',
          role: 'analyst',
          reviewer_can_run_agent: false,
        },
      ],
    },
    {
      organization_id: 'org_2',
      name: '合作伙伴',
      slug: 'partner',
      role: 'member',
      can_create_workspace: false,
      workspaces: [],
    },
  ])
})

describe('OrganizationWorkspaceSwitcher', () => {
  it('按组织分组并只在展开时加载可访问工作区', async () => {
    const onSwitchWorkspace = vi.fn().mockResolvedValue(undefined)
    render(
      <OrganizationWorkspaceSwitcher
        currentWorkspace={currentWorkspace}
        switchingWorkspaceId={null}
        onSwitchWorkspace={onSwitchWorkspace}
        onWorkspacesChanged={() => Promise.resolve()}
      />,
    )

    expect(getOrganizations).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: /切换组织或工作区/ }))

    const switcher = await screen.findByRole('dialog', { name: '切换组织或工作区' })
    expect(getOrganizations).toHaveBeenCalledTimes(1)
    expect(switcher).toHaveTextContent('这里只显示你可以访问的工作区')
    expect(switcher).toHaveTextContent('ARTIFEX')
    expect(switcher).toHaveTextContent('合作伙伴')
    expect(within(switcher).getByRole('button', { name: /岗位研究/ })).toBeDisabled()
    expect(within(switcher).getAllByRole('button', { name: '新建' })).toHaveLength(1)

    await userEvent.click(within(switcher).getByRole('button', { name: /校园招聘/ }))
    await waitFor(() => expect(onSwitchWorkspace).toHaveBeenCalledWith('ws_2'))
  })

  it('从切换器底部用居中弹窗新建组织', async () => {
    render(
      <OrganizationWorkspaceSwitcher
        currentWorkspace={currentWorkspace}
        switchingWorkspaceId={null}
        onSwitchWorkspace={() => Promise.resolve()}
        onWorkspacesChanged={() => Promise.resolve()}
      />,
    )

    await userEvent.click(screen.getByRole('button', { name: /切换组织或工作区/ }))
    await userEvent.click(await screen.findByRole('button', { name: '新建组织' }))

    const modal = screen.getByRole('dialog', { name: '新建组织' })
    expect(modal).toHaveClass('rw-modal')
    expect(within(modal).getByRole('textbox', { name: /组织名称/ })).toBeVisible()
    expect(within(modal).queryByLabelText(/首个工作区名称/)).toBeNull()
  })
})

describe('CreateWorkspaceDrawer', () => {
  it('使用居中弹窗而不是侧边抽屉', () => {
    render(
      <CreateWorkspaceDrawer
        organizationId="org_1"
        organizationName="ARTIFEX"
        onClose={() => {}}
        onEnterWorkspace={() => Promise.resolve()}
      />,
    )

    const dialog = screen.getByRole('dialog', { name: '新建工作区' })
    expect(dialog).toHaveClass('rw-modal')
    expect(dialog).not.toHaveClass('rw-drawer')
  })

  it('名称改变后生成新的幂等键', async () => {
    vi.mocked(createWorkspace).mockRejectedValue(
      new ApiRequestError(0, 'NETWORK_ERROR', 'network'),
    )
    render(
      <CreateWorkspaceDrawer
        organizationId="org_1"
        organizationName="ARTIFEX"
        onClose={() => {}}
        onEnterWorkspace={() => Promise.resolve()}
      />,
    )

    const input = screen.getByRole('textbox', { name: '工作区名称' })
    await userEvent.type(input, '校园招聘')
    await userEvent.click(screen.getByRole('button', { name: '创建工作区' }))
    await screen.findByRole('alert')
    const firstKey = vi.mocked(createWorkspace).mock.calls[0]?.[2].idempotencyKey

    await userEvent.clear(input)
    await userEvent.type(input, '海外招聘')
    await userEvent.click(screen.getByRole('button', { name: '创建工作区' }))
    await waitFor(() => expect(createWorkspace).toHaveBeenCalledTimes(2))
    const secondKey = vi.mocked(createWorkspace).mock.calls[1]?.[2].idempotencyKey

    expect(firstKey).toMatch(/^artifex-workspace-create-/)
    expect(secondKey).toMatch(/^artifex-workspace-create-/)
    expect(secondKey).not.toBe(firstKey)
  })
})
