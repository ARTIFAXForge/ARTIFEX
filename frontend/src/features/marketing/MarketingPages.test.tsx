import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import MarketingHomePage from './MarketingHomePage.tsx'
import TechnicalDetailsPage from './TechnicalDetailsPage.tsx'

describe('MarketingHomePage', () => {
  it('keeps exactly the two requested actions on the public homepage', () => {
    render(<MarketingHomePage />)

    const page = document.querySelector('.marketing-page')
    expect(page).not.toBeNull()
    const links = within(page as HTMLElement).getAllByRole('link')

    expect(links).toHaveLength(2)
    expect(links[0]).toHaveTextContent('进入系统')
    expect(links[0]).toHaveAttribute('href', '/login')
    expect(links[1]).toHaveTextContent('技术详解')
    expect(links[1]).toHaveAttribute('href', '/technology')
    expect(within(page as HTMLElement).queryByRole('button')).not.toBeInTheDocument()
  })

  it('presents decision outcomes without exposing acceptance-test figures', () => {
    render(<MarketingHomePage />)

    expect(screen.queryByText('120')).not.toBeInTheDocument()
    expect(screen.getByText('变化，早一点看见。')).toBeVisible()
    expect(screen.getByText('合适，不止一个分数。')).toBeVisible()
    expect(screen.getByText('差距，也能成为方向。')).toBeVisible()
    expect(
      screen.getByRole('heading', {
        name: /清楚，贯穿每一步。从看见，到行动。/,
      }),
    ).toBeVisible()
  })
})

describe('TechnicalDetailsPage', () => {
  it('keeps the reserved documentation route in an explicit 404 state', () => {
    render(<TechnicalDetailsPage />)

    expect(
      screen.getByRole('heading', {
        name: '技术文档，暂未接入。',
      }),
    ).toBeVisible()
    expect(screen.getByText('404 / DOCUMENTATION OFFLINE')).toBeVisible()
    expect(screen.getByText(/完整的架构、数据链路与评测说明将在后续文档版本中开放/)).toBeVisible()
    expect(screen.getByRole('link', { name: '返回 ARTIFEX 首页' })).toHaveAttribute(
      'href',
      '/',
    )
  })
})
