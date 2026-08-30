import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { AgentMessage } from '../agent/types'
import { ChatThread } from './ChatThread'

function userMessage(id: string, sequence: number, text: string): AgentMessage {
  return {
    message_id: id,
    session_id: 'sess_1',
    run_id: `run_${sequence}`,
    sequence,
    role: 'user',
    message_type: 'user_message',
    content_schema_version: '1',
    content: { text },
    pending_input_id: null,
    created_at: `2026-08-14T00:00:0${sequence}Z`,
  }
}

function renderThread(sessionId: string, messages: AgentMessage[]) {
  return (
    <ChatThread
      sessionId={sessionId}
      run={null}
      events={[]}
      messages={messages}
      pendingInput={null}
      action={null}
      answerErrors={{}}
      actionError={null}
      error={null}
      streamStatus="idle"
      isRestoring={false}
      isAnswering={false}
      isActionLoading={false}
      isDecidingAction={false}
      onAnswer={vi.fn()}
      onDecideAction={vi.fn()}
      onDismissError={vi.fn()}
    />
  )
}

describe('ChatThread scroll following', () => {
  it('follows new turns near the bottom, preserves history reading, and resets on Session switch', () => {
    const first = userMessage('msg_1', 1, '第一条')
    const second = userMessage('msg_2', 2, '第二条')
    const third = userMessage('msg_3', 3, '第三条')
    const view = render(renderThread('sess_1', [first]))
    const thread = screen.getByRole('log')
    Object.defineProperties(thread, {
      clientHeight: { configurable: true, value: 200 },
      scrollHeight: { configurable: true, value: 1_000 },
    })

    thread.scrollTop = 100
    fireEvent.scroll(thread)
    view.rerender(renderThread('sess_1', [first, second]))
    expect(thread.scrollTop).toBe(100)

    thread.scrollTop = 790
    fireEvent.scroll(thread)
    view.rerender(renderThread('sess_1', [first, second, third]))
    expect(thread.scrollTop).toBe(1_000)

    thread.scrollTop = 100
    fireEvent.scroll(thread)
    view.rerender(renderThread('sess_2', [userMessage('msg_4', 4, '新会话')]))
    expect(thread.scrollTop).toBe(1_000)
  })
})
