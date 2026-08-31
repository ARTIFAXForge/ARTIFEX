import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import MarketingHomePage from './MarketingHomePage.tsx'
import TechnicalDetailsPage from './TechnicalDetailsPage.tsx'

describe('MarketingHomePage', () => {
  it('keeps the first-screen actions unchanged', () => {
    render(<MarketingHomePage />)

    const hero = document.querySelector('.marketing-hero')
    expect(hero).not.toBeNull()
    const links = within(hero as HTMLElement).getAllByRole('link')

    expect(links).toHaveLength(2)
    expect(links[0]).toHaveTextContent('进入系统')
    expect(links[0]).toHaveAttribute('href', '/login')
    expect(links[1]).toHaveTextContent('技术详解')
    expect(links[1]).toHaveAttribute('href', '/technology')
  })

  it('turns the remaining homepage into a user-facing decision story', () => {
    render(<MarketingHomePage />)

    expect(document.querySelector('[data-marketing-journey]')).not.toBeNull()
    expect(document.querySelectorAll('[data-meter-scene]')).toHaveLength(3)
    expect(screen.queryByText('120')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '岗位先变，计划不必后知后觉。' })).toBeVisible()
    expect(screen.getByRole('heading', { name: '合适与否，要说得清。' })).toBeVisible()
    expect(screen.getByRole('heading', { name: '差距不是结论，是下一步。' })).toBeVisible()
    expect(screen.getByText('真正的创新，不是多一个答案')).toBeVisible()

    const closing = document.querySelector('.marketing-next')
    expect(closing).not.toBeNull()
    expect(within(closing as HTMLElement).getAllByRole('link')).toHaveLength(1)
    expect(screen.queryByRole('link', { name: '了解可信机制' })).not.toBeInTheDocument()
  })

  it('lets people explore the four trust promises without hiding their copy', () => {
    render(<MarketingHomePage />)

    const composition = screen.getByRole('button', {
      name: /看懂组合要求，不拿关键词凑分。/,
    })
    fireEvent.click(composition)

    expect(composition).toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelector('.marketing-trust__layout')).toHaveAttribute('data-active', '1')
    expect(document.querySelector('.trust-lens')).toBeNull()
    expect(screen.getByText(/复杂要求按真实含义参与判断/)).toBeInTheDocument()
  })
})

describe('TechnicalDetailsPage', () => {
  it('explains the trust mechanism in user language instead of a 404 placeholder', () => {
    render(<TechnicalDetailsPage />)

    expect(
      screen.getByRole('heading', {
        name: /好的判断，\s*不只要聪明。\s*还要能被相信。/,
      }),
    ).toBeVisible()
    expect(screen.getByRole('heading', { name: '不把准备说成结果。' })).toBeVisible()
    expect(document.querySelectorAll('[data-marketing-scene^="guide-"]')).toHaveLength(4)
    expect(document.querySelectorAll('[data-difference-item]')).toHaveLength(4)
    expect(document.querySelector('.method-trace')).not.toBeNull()
    expect(document.querySelector('.method-field__ring')).toBeNull()

    const continuousTail = document.querySelector('.technology-guide-tail')
    expect(continuousTail).not.toBeNull()
    expect(continuousTail?.querySelectorAll('section')).toHaveLength(3)
    expect(screen.queryByText('404 / DOCUMENTATION OFFLINE')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: '返回 ARTIFEX 首页' })).toHaveAttribute(
      'href',
      '/',
    )
  })
})
