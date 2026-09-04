import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import { LanguageDialog } from './LanguageDialog'

it('focuses the selected language and delegates Escape to the shared modal lifecycle', () => {
  const onClose = vi.fn()
  render(
    <LanguageDialog value="en-US" onChange={vi.fn()} onClose={onClose} />,
  )

  expect(screen.getByRole('button', { name: /English/ })).toHaveFocus()
  fireEvent.keyDown(document, { key: 'Escape' })
  expect(onClose).toHaveBeenCalledOnce()
})
