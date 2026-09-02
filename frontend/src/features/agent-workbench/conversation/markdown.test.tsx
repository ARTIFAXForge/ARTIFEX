import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { renderMarkdown } from './markdown'

describe('Agent markdown rendering', () => {
  it('renders headings, mixed lists, paragraphs and inline emphasis', () => {
    const source = '# Title\r\n## Section\n### Detail\nBefore **bold** and *italic* with `code`.\nAnother line\n\n- first\n+ second\n1. ordered\n2) next\nAfter list'
    const { container } = render(<>{renderMarkdown(source)}</>)
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Title')
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Section')
    expect(screen.getByRole('heading', { level: 3 })).toHaveTextContent('Detail')
    expect(container.querySelector('strong')).toHaveTextContent('bold')
    expect(container.querySelector('em')).toHaveTextContent('italic')
    expect(container.querySelector('code')).toHaveTextContent('code')
    expect(container.querySelectorAll('ul li')).toHaveLength(2)
    expect(container.querySelectorAll('ol li')).toHaveLength(2)
    expect(container.querySelectorAll('p')).toHaveLength(2)
  })

  it('keeps complete and partially streamed code blocks literal', () => {
    const { container } = render(<>{renderMarkdown('before\n```ts\n<script>alert(1)</script>\n**literal**\n```\n- list\n```\nunclosed')}</>)
    expect(container.querySelectorAll('pre code')).toHaveLength(2)
    expect(container.querySelector('pre code')).toHaveTextContent('<script>alert(1)</script>')
    expect(container.querySelectorAll('script, strong')).toHaveLength(0)
    expect(container.querySelectorAll('pre code')[1]).toHaveTextContent('unclosed')
  })

  it('allows only HTTP(S) links and never injects model-generated HTML', () => {
    const { container } = render(<>{renderMarkdown('[safe](https://example.com) [http](HTTP://example.com) [bad](javascript:alert) [data](data:text/html,test) <img src=x onerror=alert(1)>')}</>)
    expect(screen.getAllByRole('link')).toHaveLength(2)
    expect(screen.getByRole('link', { name: 'safe' })).toHaveAttribute('rel', 'noreferrer noopener')
    expect(screen.getByRole('link', { name: 'http' })).toHaveAttribute('target', '_blank')
    expect(container).toHaveTextContent('[bad](javascript:alert)')
    expect(container.querySelector('img')).toBeNull()
  })

  it('handles empty input and preserves unsupported syntax', () => {
    const { container, rerender } = render(<>{renderMarkdown('')}</>)
    expect(container).toBeEmptyDOMElement()
    rerender(<>{renderMarkdown('#### literal\nunfinished **bold')}</>)
    expect(screen.queryByRole('heading')).toBeNull()
    expect(container).toHaveTextContent('unfinished **bold')
  })
})
