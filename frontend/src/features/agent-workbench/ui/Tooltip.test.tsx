import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { Tooltip } from './Tooltip'

describe('Tooltip', () => {
  it('点击切换控件后立即关闭提示，同时保留键盘焦点', async () => {
    const user = userEvent.setup()
    render(
      <Tooltip label="收起运行详情" dismissOnClick>
        <button type="button">切换详情</button>
      </Tooltip>,
    )
    const button = screen.getByRole('button', { name: '切换详情' })

    await user.hover(button)
    expect(screen.getByRole('tooltip')).toHaveTextContent('收起运行详情')

    await user.click(button)

    expect(screen.queryByRole('tooltip')).toBeNull()
    expect(button).toHaveFocus()
  })
})
