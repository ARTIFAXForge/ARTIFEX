import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { AppErrorBoundary } from './AppErrorBoundary'

function Boom({ message = '渲染炸了' }: { message?: string }): never {
  throw new Error(message)
}

describe('AppErrorBoundary', () => {
  beforeEach(() => {
    // React logs the caught error itself; silence it so the run stays readable.
    vi.spyOn(console, 'error').mockImplementation(() => {})
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('renders its children when nothing throws', () => {
    render(
      <AppErrorBoundary>
        <p>正常内容</p>
      </AppErrorBoundary>,
    )

    expect(screen.getByText('正常内容')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows a recovery surface instead of a blank page when a child throws', () => {
    render(
      <AppErrorBoundary>
        <Boom />
      </AppErrorBoundary>,
    )

    const alert = screen.getByRole('alert')
    expect(alert).toBeInTheDocument()
    expect(screen.getByText('这个界面加载失败了')).toBeInTheDocument()
    expect(screen.queryByText('渲染炸了')).not.toBeInTheDocument()
  })

  it('reports the caught error to the caller', () => {
    const onError = vi.fn()
    render(
      <AppErrorBoundary onError={onError}>
        <Boom message="上报用" />
      </AppErrorBoundary>,
    )

    expect(onError).toHaveBeenCalledTimes(1)
    expect(onError.mock.calls[0][0]).toBeInstanceOf(Error)
    expect((onError.mock.calls[0][0] as Error).message).toBe('上报用')
  })

  it('recovers when the user retries and the child no longer throws', async () => {
    const user = userEvent.setup()
    // The transient condition lives outside React, so the retry re-render sees
    // it already cleared — the same shape as a failed request that now succeeds.
    let shouldThrow = true

    function Flaky() {
      if (shouldThrow) throw new Error('第一次失败')
      return <p>恢复后的内容</p>
    }

    render(
      <AppErrorBoundary>
        <Flaky />
      </AppErrorBoundary>,
    )

    expect(screen.getByText('这个界面加载失败了')).toBeInTheDocument()
    shouldThrow = false
    await user.click(screen.getByRole('button', { name: '重试当前视图' }))
    expect(await screen.findByText('恢复后的内容')).toBeInTheDocument()
  })

  it('clears a caught error when the route key changes', () => {
    const { rerender } = render(
      <AppErrorBoundary resetKey="/app/jobs">
        <Boom />
      </AppErrorBoundary>,
    )
    expect(screen.getByRole('alert')).toBeInTheDocument()

    rerender(
      <AppErrorBoundary resetKey="/app/skills">
        <p>切换后的页面</p>
      </AppErrorBoundary>,
    )
    expect(screen.getByText('切换后的页面')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('keeps showing the error while the route key is unchanged', () => {
    const { rerender } = render(
      <AppErrorBoundary resetKey="/app/jobs">
        <Boom />
      </AppErrorBoundary>,
    )

    rerender(
      <AppErrorBoundary resetKey="/app/jobs">
        <p>不该出现</p>
      </AppErrorBoundary>,
    )
    expect(screen.getByRole('alert')).toBeInTheDocument()
    expect(screen.queryByText('不该出现')).not.toBeInTheDocument()
  })

  it('offers a full reload as the second recovery', async () => {
    const user = userEvent.setup()
    const reload = vi.fn()
    const original = window.location
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { ...original, reload },
    })

    render(
      <AppErrorBoundary>
        <Boom />
      </AppErrorBoundary>,
    )
    await user.click(screen.getByRole('button', { name: '重新加载应用' }))
    expect(reload).toHaveBeenCalledTimes(1)

    Object.defineProperty(window, 'location', {
      configurable: true,
      value: original,
    })
  })
})
