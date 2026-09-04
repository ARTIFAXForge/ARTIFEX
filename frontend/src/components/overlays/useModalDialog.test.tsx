import { useState, type ReactNode } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import { useModalDialog } from './useModalDialog'

function TestModal({ onClose }: { onClose: () => void }) {
  const { initialFocusRef, panelRef } = useModalDialog<
    HTMLButtonElement,
    HTMLDivElement
  >({ onClose })

  return (
    <div ref={panelRef} role="dialog" aria-label="Test modal" tabIndex={-1}>
      <button ref={initialFocusRef} type="button">First action</button>
      <button type="button">Last action</button>
    </div>
  )
}

function NamedModal({
  children,
  name,
  onClose,
}: {
  children?: ReactNode
  name: string
  onClose: () => void
}) {
  const { initialFocusRef, panelRef } = useModalDialog<
    HTMLButtonElement,
    HTMLDivElement
  >({ onClose })
  return (
    <div ref={panelRef} role="dialog" aria-label={`${name} modal`} tabIndex={-1}>
      <button ref={initialFocusRef} type="button">{name} action</button>
      {children}
    </div>
  )
}

it('traps focus, closes on Escape, locks scrolling, and restores the opener', async () => {
  const user = userEvent.setup()
  const onClose = vi.fn()

  function Harness() {
    const [open, setOpen] = useState(false)
    return (
      <>
        <button type="button" onClick={() => setOpen(true)}>Open modal</button>
        <button type="button">Background action</button>
        {open && (
          <TestModal
            onClose={() => {
              onClose()
              setOpen(false)
            }}
          />
        )}
      </>
    )
  }

  render(<Harness />)
  const opener = screen.getByRole('button', { name: 'Open modal' })
  await user.click(opener)

  expect(screen.getByRole('button', { name: 'First action' })).toHaveFocus()
  expect(document.body.style.overflow).toBe('hidden')

  screen.getByRole('button', { name: 'Last action' }).focus()
  fireEvent.keyDown(document, { key: 'Tab' })
  expect(screen.getByRole('button', { name: 'First action' })).toHaveFocus()

  screen.getByRole('button', { name: 'Background action' }).focus()
  fireEvent.keyDown(document, { key: 'Tab', shiftKey: true })
  expect(screen.getByRole('button', { name: 'Last action' })).toHaveFocus()

  fireEvent.keyDown(document, { key: 'Escape' })
  expect(onClose).toHaveBeenCalledOnce()
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(opener).toHaveFocus()
  expect(document.body.style.overflow).toBe('')
})

it('keeps a same-commit nested dialog on top and restores through its parent', async () => {
  const user = userEvent.setup()
  const closeOrder: string[] = []

  function Harness() {
    const [outerOpen, setOuterOpen] = useState(false)
    const [innerOpen, setInnerOpen] = useState(true)
    return (
      <>
        <button type="button" onClick={() => {
          setInnerOpen(true)
          setOuterOpen(true)
        }}>
          Open nested modals
        </button>
        {outerOpen && (
          <NamedModal
            name="Outer"
            onClose={() => {
              closeOrder.push('outer')
              setOuterOpen(false)
            }}
          >
            {innerOpen && (
              <NamedModal
                name="Inner"
                onClose={() => {
                  closeOrder.push('inner')
                  setInnerOpen(false)
                }}
              />
            )}
          </NamedModal>
        )}
      </>
    )
  }

  render(<Harness />)
  const opener = screen.getByRole('button', { name: 'Open nested modals' })
  await user.click(opener)

  expect(screen.getByRole('button', { name: 'Inner action' })).toHaveFocus()
  fireEvent.keyDown(document, { key: 'Escape' })
  expect(closeOrder).toEqual(['inner'])
  expect(screen.getByRole('button', { name: 'Outer action' })).toHaveFocus()

  fireEvent.keyDown(document, { key: 'Escape' })
  expect(closeOrder).toEqual(['inner', 'outer'])
  expect(opener).toHaveFocus()
})

it('restores the original opener when a nested modal tree unmounts together', () => {
  const opener = document.createElement('button')
  document.body.append(opener)
  opener.focus()

  const { rerender } = render(
    <NamedModal name="Outer" onClose={() => {}} />,
  )
  rerender(
    <NamedModal name="Outer" onClose={() => {}}>
      <NamedModal name="Inner" onClose={() => {}} />
    </NamedModal>,
  )
  expect(screen.getByRole('button', { name: 'Inner action' })).toHaveFocus()

  rerender(<></>)
  expect(opener).toHaveFocus()
  opener.remove()
})
