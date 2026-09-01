import { readFileSync } from 'node:fs'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ParticleLogo } from './ParticleLogo'

describe('ARTIFEX 粒子产品标识', () => {
  it('保留产品标识语义，并把 Canvas 限定为无交互装饰层', () => {
    const { container } = render(<ParticleLogo />)

    expect(screen.getByRole('img', { name: 'ARTIFEX' })).toBeInTheDocument()
    expect(screen.queryByText('ARTIFEX')).toBeNull()
    const canvas = container.querySelector('canvas.dsh-particle-logo__canvas')
    expect(canvas).toHaveAttribute('aria-hidden', 'true')
    expect(canvas).not.toHaveAttribute('tabindex')
  })

  it('浅色主题略深，深色主题保持原浅灰色', () => {
    const styles = readFileSync(
      'src/features/agent-workbench/conversation/conversation.css',
      'utf8',
    )

    expect(styles).toContain('--dsh-particle-logo-rgb: 174, 176, 178')
    expect(styles).toContain('--dsh-particle-logo-rgb: 188, 190, 192')
    expect(styles).toContain('background: rgb(var(--dsh-particle-logo-rgb))')
    expect(styles).not.toContain('--dsh-particle-logo-rgb: 255, 255, 255')
  })
})
