import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  buildAgentRunRequest,
  buildAgentWebSocketUrl,
  readInputQuestions,
  toIntegerAtLeast,
  updatePendingMessagesByRun,
} from './agentTestUtils.ts'

describe('agent test utilities', () => {
  it('matches the Agent run contract with optional reasoning effort', () => {
    const base = {
      workflowName: 'person_job_matching',
      workflowVersion: '1',
      purpose: '测试思考强度',
      userMessage: '分析候选人',
      budget: {
        max_turns: 8,
        max_llm_requests: 12,
        max_tool_calls: 16,
        max_repeated_action: 2,
      },
    }

    assert.deepEqual(
      buildAgentRunRequest({ ...base, reasoningEffort: '' }),
      {
        workflow_name: 'person_job_matching',
        workflow_version: '1',
        purpose: '测试思考强度',
        mode: 'ask_me',
        user_message: '分析候选人',
        budget: base.budget,
      },
    )
    assert.equal(
      buildAgentRunRequest({ ...base, reasoningEffort: 'high' })
        .reasoning_effort,
      'high',
    )
  })

  it('builds a same-origin websocket URL from the API base path', () => {
    assert.equal(
      buildAgentWebSocketUrl(
        '/api/v1',
        'https://example.test/app',
        'ws_demo',
        41,
      ),
      'wss://example.test/api/v1/agent/events?workspace_id=ws_demo&after_sequence=41',
    )
  })

  it('supports absolute API bases and normalizes input questions', () => {
    assert.equal(
      buildAgentWebSocketUrl(
        'http://localhost:8000/api/v1/',
        'http://localhost:5173',
        'ws%2Fdemo',
        -1,
      ),
      'ws://localhost:8000/api/v1/agent/events?workspace_id=ws%252Fdemo&after_sequence=0',
    )

    assert.deepEqual(
      readInputQuestions({
        questions: [
          {
            question_id: 'target_job',
            prompt: '目标岗位',
            options: ['后端工程师', { value: '算法工程师' }],
          },
          null,
        ],
      }),
      [
        {
          questionId: 'target_job',
          prompt: '目标岗位',
          options: [
            { label: '后端工程师' },
            { label: '算法工程师', description: undefined },
          ],
        },
      ],
    )
  })

  it('keeps pending input isolated by run and only clears the target run', () => {
    type Message = {
      run_id: string | null
      message_type: string
      message_id: string
    }
    const terminalTypes = new Set(['run.input_received', 'run.completed'])
    const runA: Message = {
      run_id: 'run-a',
      message_type: 'input_request',
      message_id: 'message-a',
    }
    const runB: Message = {
      run_id: 'run-b',
      message_type: 'input_request',
      message_id: 'message-b',
    }

    let pending = updatePendingMessagesByRun(
      new Map<string, Message>(),
      { run_id: 'run-a', event_type: 'run.input_requested', message: runA },
      terminalTypes,
    )
    pending = updatePendingMessagesByRun(
      pending,
      { run_id: 'run-b', event_type: 'run.input_requested', message: runB },
      terminalTypes,
    )
    pending = updatePendingMessagesByRun(
      pending,
      { run_id: 'run-b', event_type: 'run.completed', message: null },
      terminalTypes,
    )

    assert.equal(pending.get('run-a'), runA)
    assert.equal(pending.has('run-b'), false)
  })

  it('enforces the backend integer lower bound', () => {
    assert.equal(toIntegerAtLeast('0', 1, 1), 1)
    assert.equal(toIntegerAtLeast('-4', 1, 1), 1)
    assert.equal(toIntegerAtLeast('3.9', 1, 1), 3)
    assert.equal(toIntegerAtLeast('invalid', 2, 1), 2)
  })
})
