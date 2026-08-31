import { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ThemedSelect } from './ThemedSelect'

function ControlledSelect({ onChange = vi.fn() }: { onChange?: (value: string) => void }) {
  const [value, setValue] = useState('member')
  return (
    <div>
      <label htmlFor="role-select">角色</label>
      <ThemedSelect
        id="role-select"
        value={value}
        onValueChange={(nextValue) => {
          setValue(nextValue)
          onChange(nextValue)
        }}
      >
        <option value="member">成员</option>
        <option value="analyst">分析师</option>
        <option value="admin" disabled>管理员</option>
      </ThemedSelect>
    </div>
  )
}

describe('ThemedSelect', () => {
  it('uses a themed listbox and updates a controlled value', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<ControlledSelect onChange={onChange} />)

    const combobox = screen.getByRole('combobox', { name: '角色' })
    expect(combobox).toHaveAttribute('data-value', 'member')
    expect(document.querySelector('select')).toBeNull()

    await user.click(combobox)
    expect(screen.getByRole('listbox')).toBeVisible()
    expect(screen.getByRole('option', { name: '成员' })).toHaveAttribute('aria-selected', 'true')

    await user.click(screen.getByRole('option', { name: '分析师' }))
    expect(onChange).toHaveBeenCalledWith('analyst')
    expect(combobox).toHaveAttribute('data-value', 'analyst')
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })

  it('supports keyboard navigation and does not select disabled options', async () => {
    const user = userEvent.setup()
    render(<ControlledSelect />)
    const combobox = screen.getByRole('combobox', { name: '角色' })

    combobox.focus()
    await user.keyboard('{ArrowDown}{ArrowDown}{Enter}')
    expect(combobox).toHaveAttribute('data-value', 'analyst')

    await user.keyboard('{Enter}{Escape}')
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    expect(combobox).toHaveFocus()
  })

  it('keeps disabled selectors closed', async () => {
    const user = userEvent.setup()
    render(
      <ThemedSelect aria-label="模型" value="" disabled>
        <option value="">没有可用模型</option>
      </ThemedSelect>,
    )

    const combobox = screen.getByRole('combobox', { name: '模型' })
    expect(combobox).toBeDisabled()
    await user.click(combobox)
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })

  it('keeps a dialog menu inside the browser top layer', async () => {
    const user = userEvent.setup()
    render(
      <dialog open aria-label="成员抽屉">
        <ThemedSelect aria-label="角色" value="analyst">
          <option value="analyst">分析师</option>
          <option value="reviewer">审核员</option>
        </ThemedSelect>
      </dialog>,
    )

    await user.click(screen.getByRole('combobox', { name: '角色' }))
    expect(screen.getByRole('dialog', { name: '成员抽屉' })).toContainElement(
      screen.getByRole('listbox'),
    )
  })
})
