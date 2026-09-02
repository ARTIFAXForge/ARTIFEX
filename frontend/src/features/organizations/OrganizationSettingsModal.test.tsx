import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  deleteOrganization,
  updateOrganization,
} from './api.ts'
import { OrganizationSettingsModal } from './OrganizationSettingsModal.tsx'
import type { OrganizationSummary } from './types.ts'

vi.mock('./api.ts', () => ({
  deleteOrganization: vi.fn(),
  updateOrganization: vi.fn(),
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

const ownerOrganization: OrganizationSummary = {
  organization_id: 'org_1',
  name: 'ARTIFEX',
  slug: 'artifex',
  role: 'owner',
  can_create_workspace: true,
  workspaces: [],
}

beforeEach(() => {
  window.localStorage.clear()
  vi.clearAllMocks()
})

describe('OrganizationSettingsModal', () => {
  it('所有者可以重命名空组织', async () => {
    const updated = { ...ownerOrganization, name: 'ARTIFEX Labs' }
    vi.mocked(updateOrganization).mockResolvedValue(updated)
    const onChanged = vi.fn()
    render(
      <OrganizationSettingsModal
        organization={ownerOrganization}
        onClose={() => {}}
        onOrganizationChanged={onChanged}
      />,
    )

    const modal = screen.getByRole('dialog', { name: 'ARTIFEX' })
    const nameInput = within(modal).getByRole('textbox', { name: /^组织名称/ })
    await waitFor(() => expect(nameInput).not.toBeDisabled())
    await userEvent.clear(nameInput)
    await userEvent.type(nameInput, '  ARTIFEX Labs  ')
    await userEvent.click(within(modal).getByRole('button', { name: '保存名称' }))

    await waitFor(() => {
      expect(updateOrganization).toHaveBeenCalledWith('org_1', { name: 'ARTIFEX Labs' })
    })
    expect(onChanged).toHaveBeenCalledWith(updated)
  })

  it('仅在名称完全匹配时永久删除空组织', async () => {
    vi.mocked(deleteOrganization).mockResolvedValue(undefined)
    const onChanged = vi.fn()
    const onClose = vi.fn()
    render(
      <OrganizationSettingsModal
        organization={ownerOrganization}
        onClose={onClose}
        onOrganizationChanged={onChanged}
      />,
    )

    const modal = screen.getByRole('dialog', { name: 'ARTIFEX' })
    await userEvent.click(await within(modal).findByRole('button', { name: '删除组织' }))
    const deleteButton = within(modal).getByRole('button', { name: '永久删除' })
    expect(deleteButton).toBeDisabled()
    await userEvent.type(within(modal).getByRole('textbox', { name: /请输入「ARTIFEX」/ }), 'ARTIFEX')
    await userEvent.click(deleteButton)

    await waitFor(() => {
      expect(deleteOrganization).toHaveBeenCalledWith('org_1', { confirmation_name: 'ARTIFEX' })
    })
    expect(onChanged).toHaveBeenCalledWith(null)
    expect(onClose).toHaveBeenCalledOnce()
  })

  it('普通成员只能查看且看不到危险操作', async () => {
    const memberOrganization: OrganizationSummary = {
      ...ownerOrganization,
      role: 'member',
      can_create_workspace: false,
    }
    render(
      <OrganizationSettingsModal
        organization={memberOrganization}
        onClose={() => {}}
        onOrganizationChanged={() => {}}
      />,
    )

    const modal = screen.getByRole('dialog', { name: 'ARTIFEX' })
    expect(await within(modal).findByText('组织成员')).toBeVisible()
    expect(within(modal).getByRole('textbox', { name: /^组织名称/ })).toHaveAttribute('readonly')
    expect(within(modal).queryByText('危险操作')).toBeNull()
  })
})
