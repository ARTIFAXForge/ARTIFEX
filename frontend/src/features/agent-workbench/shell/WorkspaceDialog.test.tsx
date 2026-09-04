import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

import { WorkspaceDialog } from './WorkspaceDialog'

beforeEach(() => {
  window.localStorage.setItem('artifex:language', 'en-US')
})

it('focuses its close action and traps keyboard focus in the workspace picker', () => {
  const onClose = vi.fn()
  render(
    <WorkspaceDialog
      workspaces={[
        {
          organization_id: 'org-1',
          organization_name: 'ARTIFEX',
          workspace_id: 'workspace-1',
          workspace_name: 'Current workspace',
          role: 'owner',
          reviewer_can_run_agent: false,
        },
      ]}
      currentWorkspaceId="workspace-1"
      switchingWorkspaceId={null}
      onSwitchWorkspace={vi.fn().mockResolvedValue(undefined)}
      onWorkspacesChanged={vi.fn().mockResolvedValue(undefined)}
      onClose={onClose}
    />,
  )

  const close = screen.getByRole('button', { name: 'Close workspace window' })
  const create = screen.getByRole('button', { name: 'Create workspace' })
  expect(close).toHaveFocus()

  create.focus()
  fireEvent.keyDown(document, { key: 'Tab' })
  expect(close).toHaveFocus()

  fireEvent.keyDown(document, { key: 'Escape' })
  expect(onClose).toHaveBeenCalledOnce()
})
