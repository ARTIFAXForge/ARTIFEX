import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AgentPendingInput } from '../../agent/types'
import { QuestionCard } from './QuestionCard'

const pending: AgentPendingInput = {
  pending_input_id: 'input_1', pending_input_version: 1, checkpoint_version: 1,
  questions: [
    { question_id: 'choice', prompt: 'Choose a field', options: ['AI', 'Data'] },
    { question_id: 'text', prompt: 'Describe the role', options: [] },
  ],
}
beforeEach(() => window.localStorage.setItem('artifex:language', 'en-US'))

describe('Agent follow-up questions', () => {
  it('keeps answers across pages, validates incomplete submissions and submits the full answer set', () => {
    const onSubmit = vi.fn()
    render(<QuestionCard pending={pending} errors={{}} isSubmitting={false} onSubmit={onSubmit} />)
    const card = screen.getByRole('group')
    fireEvent.keyDown(card, { key: '0' })
    fireEvent.keyDown(card, { key: '9' })
    fireEvent.keyDown(card, { key: 'a' })
    expect(screen.getAllByRole('radio').every((radio) => radio.getAttribute('aria-checked') === 'false')).toBe(true)
    fireEvent.keyDown(card, { key: '2' })
    expect(screen.getByRole('radio', { name: 'Data' })).toBeChecked()
    fireEvent.click(screen.getByRole('button', { name: 'Submit answers' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Answer every question')
    const input = screen.getByRole('textbox')
    fireEvent.change(input, { target: { value: 'Build ML systems' } })
    fireEvent.keyDown(input, { key: 'ArrowLeft' })
    expect(screen.getByRole('heading')).toHaveTextContent('Describe the role')
    fireEvent.keyDown(card, { key: 'ArrowLeft' })
    expect(screen.getByRole('radio', { name: 'Data' })).toBeChecked()
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Other field' } })
    fireEvent.keyDown(card, { key: 'ArrowRight' })
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter', ctrlKey: true })
    expect(onSubmit).toHaveBeenCalledWith({ choice: 'Other field', text: 'Build ML systems' })
  })

  it('supports minimization, pager buttons, server feedback and submitting guards', () => {
    const onSubmit = vi.fn()
    const { rerender } = render(<QuestionCard pending={pending} errors={{ choice: 'Choose another field' }} isSubmitting={false} onSubmit={onSubmit} />)
    expect(screen.getByRole('alert')).toHaveTextContent('Choose another field')
    fireEvent.click(screen.getByRole('radio', { name: 'AI' }))
    fireEvent.click(screen.getByRole('button', { name: 'Minimize follow-up' }))
    expect(screen.getByRole('heading')).toHaveTextContent('1 questions remaining')
    expect(screen.queryByRole('radiogroup')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Expand follow-up' }))
    fireEvent.click(screen.getByRole('button', { name: 'Next question' }))
    fireEvent.click(screen.getByRole('button', { name: 'Previous question' }))
    rerender(<QuestionCard pending={pending} errors={{}} isSubmitting onSubmit={onSubmit} />)
    expect(screen.getByRole('button', { name: 'Submitting…' })).toBeDisabled()
    expect(screen.getByRole('radio', { name: 'AI' })).toBeDisabled()
    fireEvent.keyDown(screen.getByRole('group'), { key: 'Enter', metaKey: true })
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('renders no card for empty questions and no pager for a single question', () => {
    const { container, rerender } = render(<QuestionCard pending={{ ...pending, questions: [] }} errors={{}} isSubmitting={false} onSubmit={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
    window.localStorage.setItem('artifex:language', 'zh-CN')
    rerender(<QuestionCard pending={{ ...pending, questions: [pending.questions[1]!] }} errors={{}} isSubmitting={false} onSubmit={vi.fn()} />)
    expect(screen.queryByRole('button', { name: '下一题' })).toBeNull()
    fireEvent.keyDown(screen.getByRole('group'), { key: '1' })
    fireEvent.click(screen.getByRole('button', { name: '收起追问' }))
    expect(screen.getByRole('heading')).toHaveTextContent('还有 1 个问题待回答')
  })
})
