import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  AgentEventStream,
  buildAgentStreamUrl,
  getAgentStreamCloseAction,
  getAgentStreamRetryDelayMs,
  parseAgentStreamFrame,
  shouldApplyStreamEvent,
  type AgentStreamSocket,
} from './agentStream.ts'
import type { AgentStreamStatus, AgentWorkspaceEvent } from './types.ts'

const endpointUrl = 'https://example.com/api/v1/agent/events'

function makeEvent(streamSequence: number): AgentWorkspaceEvent {
  return {
    event_id: `agevt_${streamSequence}`,
    stream_sequence: streamSequence,
    session_id: 'sess_1',
    run_id: 'run_1',
    run_sequence: 13,
    event_type: 'run.started',
    run: null,
    message: null,
    payload: {},
    occurred_at: '2026-08-14T10:00:03Z',
  }
}

function eventFrame(streamSequence: number): string {
  return JSON.stringify({
    type: 'agent.event',
    schema_version: 'artifex-agent-stream/1.0',
    event: makeEvent(streamSequence),
  })
}

const readyFrame = JSON.stringify({
  type: 'connection.ready',
  schema_version: 'artifex-agent-stream/1.0',
  connection_id: 'agconn_1',
  generation: 1,
  workspace_id: 'ws_default',
  head_sequence: 1_041,
  heartbeat_interval_ms: 30_000,
})

class FakeSocket implements AgentStreamSocket {
  onopen: ((event: unknown) => void) | null = null
  onmessage: ((event: { data: unknown }) => void) | null = null
  onclose: ((event: { code: number; reason?: string }) => void) | null = null
  onerror: ((event: unknown) => void) | null = null
  closedWith: number | null = null
  readonly url: string

  constructor(url: string) {
    this.url = url
  }

  close(code?: number): void {
    this.closedWith = code ?? 1000
  }

  receive(data: string): void {
    this.onmessage?.({ data })
  }

  serverClose(code: number): void {
    this.onclose?.({ code })
  }
}

type Harness = {
  stream: AgentEventStream
  sockets: FakeSocket[]
  statuses: AgentStreamStatus[]
  events: AgentWorkspaceEvent[]
  runPendingRetry: () => void
  recoverCalls: number[]
}

function makeHarness(
  options: {
    afterSequence?: number
    recover?: (afterSequence: number) => Promise<number>
  } = {},
): Harness {
  const sockets: FakeSocket[] = []
  const statuses: AgentStreamStatus[] = []
  const events: AgentWorkspaceEvent[] = []
  const recoverCalls: number[] = []
  let pendingRetry: (() => void) | null = null

  const stream = new AgentEventStream({
    workspaceId: 'ws_default',
    afterSequence: options.afterSequence ?? 0,
    endpointUrl,
    onEvent: (event) => events.push(event),
    onStatusChange: (status) => statuses.push(status),
    recover: async (afterSequence) => {
      recoverCalls.push(afterSequence)
      return options.recover
        ? await options.recover(afterSequence)
        : afterSequence
    },
    createSocket: (url) => {
      const socket = new FakeSocket(url)
      sockets.push(socket)
      return socket
    },
    scheduleRetry: (run) => {
      pendingRetry = run
      return () => {
        pendingRetry = null
      }
    },
  })

  return {
    stream,
    sockets,
    statuses,
    events,
    recoverCalls,
    runPendingRetry: () => {
      const retry = pendingRetry
      pendingRetry = null
      retry?.()
    },
  }
}

describe('agent stream url', () => {
  it('upgrades the API base to a websocket scheme and carries the cursor', () => {
    assert.equal(
      buildAgentStreamUrl(endpointUrl, {
        workspaceId: 'ws_default',
        afterSequence: 1_041,
      }),
      'wss://example.com/api/v1/agent/events?workspace_id=ws_default&after_sequence=1041',
    )
  })

  it('uses ws for a plain http base', () => {
    assert.ok(
      buildAgentStreamUrl('http://localhost:8000/api/v1/agent/events', {
        workspaceId: 'ws_default',
        afterSequence: 0,
      }).startsWith('ws://localhost:8000/'),
    )
  })

  it('encodes a workspace id that needs it', () => {
    assert.ok(
      buildAgentStreamUrl(endpointUrl, {
        workspaceId: 'ws default/1',
        afterSequence: 0,
      }).includes('workspace_id=ws+default%2F1'),
    )
  })
})

describe('agent stream frames', () => {
  it('accepts the four documented frame types', () => {
    assert.equal(parseAgentStreamFrame(readyFrame)?.type, 'connection.ready')
    assert.equal(parseAgentStreamFrame(eventFrame(1_042))?.type, 'agent.event')
    assert.equal(
      parseAgentStreamFrame(JSON.stringify({
        type: 'connection.heartbeat',
        head_sequence: 1_042,
        sent_at: '2026-08-14T10:01:30Z',
      }))?.type,
      'connection.heartbeat',
    )
    assert.equal(
      parseAgentStreamFrame(JSON.stringify({
        type: 'connection.resync_required',
        reason: 'cursor_gap',
        requested_after_sequence: 1_000,
        available_from_sequence: 1_020,
        head_sequence: 1_042,
      }))?.type,
      'connection.resync_required',
    )
  })

  it('drops anything it cannot trust', () => {
    assert.equal(parseAgentStreamFrame('not json'), null)
    assert.equal(parseAgentStreamFrame(JSON.stringify({ type: 'other' })), null)
    assert.equal(parseAgentStreamFrame(JSON.stringify({ type: 'agent.event' })), null)
    assert.equal(
      parseAgentStreamFrame(JSON.stringify({ type: 'agent.event', event: {} })),
      null,
    )
    assert.equal(parseAgentStreamFrame(new ArrayBuffer(4)), null)
  })

  it('applies an event only once the cursor has passed it', () => {
    assert.equal(shouldApplyStreamEvent(1_041, makeEvent(1_042)), true)
    assert.equal(shouldApplyStreamEvent(1_042, makeEvent(1_042)), false)
    assert.equal(shouldApplyStreamEvent(1_050, makeEvent(1_042)), false)
  })
})

describe('agent stream close handling', () => {
  it('maps every documented close code', () => {
    assert.equal(getAgentStreamCloseAction(1008), 'resync')
    assert.equal(getAgentStreamCloseAction(1011), 'retry')
    assert.equal(getAgentStreamCloseAction(4401), 'unauthorized')
    assert.equal(getAgentStreamCloseAction(4403), 'forbidden')
    assert.equal(getAgentStreamCloseAction(4400), 'stop')
  })

  it('treats an unknown or abnormal close as a transport blip', () => {
    assert.equal(getAgentStreamCloseAction(1006), 'retry')
    assert.equal(getAgentStreamCloseAction(1000), 'retry')
  })

  it('backs off from one second and caps the delay', () => {
    assert.equal(getAgentStreamRetryDelayMs(0), 1_000)
    assert.equal(getAgentStreamRetryDelayMs(1), 2_000)
    assert.equal(getAgentStreamRetryDelayMs(3), 8_000)
    assert.equal(getAgentStreamRetryDelayMs(20), 30_000)
  })
})

describe('agent event stream', () => {
  it('connects from the stored cursor and reports the connection ready', () => {
    const harness = makeHarness({ afterSequence: 1_041 })
    harness.stream.start()

    assert.equal(harness.sockets.length, 1)
    assert.ok(harness.sockets[0].url.includes('after_sequence=1041'))
    harness.sockets[0].receive(readyFrame)
    assert.deepEqual(harness.statuses, ['connecting', 'open'])
  })

  it('advances the cursor only for events it applied', () => {
    const harness = makeHarness({ afterSequence: 1_041 })
    harness.stream.start()
    harness.sockets[0].receive(readyFrame)
    harness.sockets[0].receive(eventFrame(1_042))
    harness.sockets[0].receive(eventFrame(1_042))
    harness.sockets[0].receive(eventFrame(1_043))

    assert.deepEqual(
      harness.events.map((event) => event.stream_sequence),
      [1_042, 1_043],
    )
    assert.equal(harness.stream.cursor, 1_043)
  })

  it('never lets the cursor move backwards', () => {
    const harness = makeHarness({ afterSequence: 1_041 })
    harness.stream.setCursor(1_050)
    harness.stream.setCursor(1_045)
    assert.equal(harness.stream.cursor, 1_050)
  })

  it('reconnects after a transport close and resumes from the applied cursor', () => {
    const harness = makeHarness({ afterSequence: 1_041 })
    harness.stream.start()
    harness.sockets[0].receive(readyFrame)
    harness.sockets[0].receive(eventFrame(1_042))
    harness.sockets[0].serverClose(1011)

    assert.equal(harness.statuses.at(-1), 'reconnecting')
    harness.runPendingRetry()
    assert.equal(harness.sockets.length, 2)
    assert.ok(harness.sockets[1].url.includes('after_sequence=1042'))
  })

  it('recovers over HTTP before reopening after a cursor gap', async () => {
    const harness = makeHarness({
      afterSequence: 1_000,
      recover: async () => 1_042,
    })
    harness.stream.start()
    harness.sockets[0].receive(JSON.stringify({
      type: 'connection.resync_required',
      reason: 'cursor_gap',
      requested_after_sequence: 1_000,
      available_from_sequence: 1_020,
      head_sequence: 1_042,
    }))
    harness.sockets[0].serverClose(1008)
    await Promise.resolve()
    await Promise.resolve()

    assert.deepEqual(harness.recoverCalls, [1_000])
    assert.ok(harness.statuses.includes('recovering'))
    assert.equal(harness.sockets.length, 2)
    assert.ok(harness.sockets[1].url.includes('after_sequence=1042'))
  })

  it('backs off instead of reconnecting immediately when recovery cannot advance the cursor', async () => {
    const harness = makeHarness({ afterSequence: 1_000, recover: async () => 1_000 })
    harness.stream.start()
    harness.sockets[0].serverClose(1008)
    await Promise.resolve()
    await Promise.resolve()

    assert.deepEqual(harness.recoverCalls, [1_000])
    // 游标没动就不能马上重开：同一个 after_sequence 只会再换来一次 1008。
    assert.equal(harness.sockets.length, 1)
    assert.equal(harness.statuses.at(-1), 'reconnecting')
    harness.runPendingRetry()
    assert.equal(harness.sockets.length, 2)
  })

  it('backs off when the server keeps demanding a resync', async () => {
    let head = 1_000
    const harness = makeHarness({ afterSequence: 1_000, recover: async () => (head += 10) })
    harness.stream.start()
    harness.sockets[0].serverClose(1008)
    await Promise.resolve()
    await Promise.resolve()
    // 第一次 resync 恢复后立刻重开
    assert.equal(harness.sockets.length, 2)

    harness.sockets[1].serverClose(1008)
    await Promise.resolve()
    await Promise.resolve()
    // 连续第二次 resync：等退避计时器，而不是零延迟循环
    assert.equal(harness.sockets.length, 2)
    assert.equal(harness.statuses.at(-1), 'reconnecting')
    harness.runPendingRetry()
    assert.equal(harness.sockets.length, 3)
  })

  it('stops for good when the session or the permission is rejected', () => {
    for (const [code, expected] of [[4401, 'unauthorized'], [4403, 'forbidden']] as const) {
      const harness = makeHarness()
      harness.stream.start()
      harness.sockets[0].serverClose(code)
      assert.equal(harness.statuses.at(-1), expected)
      harness.runPendingRetry()
      assert.equal(harness.sockets.length, 1)
    }
  })

  it('stops on a handshake parameter error instead of retrying it', () => {
    const harness = makeHarness()
    harness.stream.start()
    harness.sockets[0].serverClose(4400)
    assert.equal(harness.statuses.at(-1), 'stopped')
    harness.runPendingRetry()
    assert.equal(harness.sockets.length, 1)
  })

  it('ignores frames and retries once closed by the page', () => {
    const harness = makeHarness()
    harness.stream.start()
    harness.stream.close()
    assert.equal(harness.sockets[0].closedWith, 1000)

    harness.sockets[0].serverClose(1011)
    harness.runPendingRetry()
    assert.equal(harness.sockets.length, 1)
  })
})
