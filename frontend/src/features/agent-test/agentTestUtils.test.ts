import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  buildAgentWebSocketUrl,
  readInputQuestions,
} from './agentTestUtils.ts'

describe('agent test utilities', () => {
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
})
