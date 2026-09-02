import { resolveApiUrl } from '../../api/client.ts'
import type {
  AgentStreamFrame,
  AgentStreamStatus,
  AgentWorkspaceEvent,
} from './types.ts'

const streamPath = '/agent/events'
const cursorStoragePrefix = 'artifex:agent-stream-cursor'
const baseRetryDelayMs = 1_000
const maxRetryDelayMs = 30_000

/**
 * What the interface should do after the socket closes. The codes come from
 * the server's stream contract; anything else is treated as a transport blip.
 */
export type AgentStreamCloseAction =
  | 'retry'
  | 'resync'
  | 'unauthorized'
  | 'forbidden'
  | 'stop'

export function getAgentStreamCloseAction(code: number): AgentStreamCloseAction {
  switch (code) {
    case 1008:
      return 'resync'
    case 4401:
      return 'unauthorized'
    case 4403:
      return 'forbidden'
    case 4400:
      return 'stop'
    default:
      return 'retry'
  }
}

/** 1s → 2s → 4s → 8s …, capped so a long outage does not stall the reconnect. */
export function getAgentStreamRetryDelayMs(attempt: number): number {
  if (attempt <= 0) return baseRetryDelayMs
  return Math.min(baseRetryDelayMs * 2 ** attempt, maxRetryDelayMs)
}

/**
 * A browser WebSocket cannot send the workspace header, so the workspace rides
 * in the query string. The server re-checks it against the session anyway.
 */
export function buildAgentStreamUrl(
  httpUrl: string,
  options: { workspaceId: string; afterSequence: number },
): string {
  const url = new URL(httpUrl)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  url.searchParams.set('workspace_id', options.workspaceId)
  url.searchParams.set('after_sequence', String(options.afterSequence))
  return url.toString()
}

export function parseAgentStreamFrame(raw: unknown): AgentStreamFrame | null {
  if (typeof raw !== 'string') return null

  let parsed: unknown
  try {
    parsed = JSON.parse(raw)
  } catch {
    return null
  }

  if (typeof parsed !== 'object' || parsed === null) return null
  const frame = parsed as { type?: unknown }
  if (
    frame.type !== 'connection.ready' &&
    frame.type !== 'agent.event' &&
    frame.type !== 'connection.heartbeat' &&
    frame.type !== 'connection.resync_required'
  ) {
    return null
  }
  if (frame.type === 'agent.event') {
    const event = (parsed as { event?: unknown }).event
    if (typeof event !== 'object' || event === null) return null
    if (typeof (event as AgentWorkspaceEvent).stream_sequence !== 'number') {
      return null
    }
  }
  return parsed as AgentStreamFrame
}

/**
 * `stream_sequence` is strictly increasing per workspace and both the socket
 * and the HTTP recovery deliver it in order, so the applied cursor is enough
 * to drop anything the interface has already seen.
 */
export function shouldApplyStreamEvent(
  cursor: number,
  event: Pick<AgentWorkspaceEvent, 'stream_sequence'>,
): boolean {
  return event.stream_sequence > cursor
}

export function readAgentStreamCursor(workspaceId: string): number {
  try {
    const raw = window.localStorage.getItem(
      `${cursorStoragePrefix}:${workspaceId}`,
    )
    if (!raw) return 0
    const parsed = Number.parseInt(raw, 10)
    return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : 0
  } catch {
    // A blocked or full storage must not stop the stream from connecting.
    return 0
  }
}

export function writeAgentStreamCursor(
  workspaceId: string,
  cursor: number,
): void {
  try {
    window.localStorage.setItem(
      `${cursorStoragePrefix}:${workspaceId}`,
      String(cursor),
    )
  } catch {
    // Losing the cursor only costs a wider recovery on the next page load.
  }
}

/** The slice of WebSocket the stream uses, so tests can supply a fake. */
export type AgentStreamSocket = {
  onopen: ((event: unknown) => void) | null
  onmessage: ((event: { data: unknown }) => void) | null
  onclose: ((event: { code: number; reason?: string }) => void) | null
  onerror: ((event: unknown) => void) | null
  close: (code?: number, reason?: string) => void
}

export type AgentEventStreamOptions = {
  workspaceId: string
  /** Last successfully applied Workspace cursor; 0 replays from the start. */
  afterSequence: number
  onEvent: (event: AgentWorkspaceEvent) => void
  onStatusChange: (status: AgentStreamStatus) => void
  /**
   * Replays missed events over HTTP and resolves with the cursor to reconnect
   * from. Recovery owns the gap; the socket only resumes once it is applied.
   */
  recover: (afterSequence: number) => Promise<number>
  /** Absolute HTTP URL of the events endpoint; defaults to the API base. */
  endpointUrl?: string
  createSocket?: (url: string) => AgentStreamSocket
  scheduleRetry?: (run: () => void, delayMs: number) => () => void
}

function defaultCreateSocket(url: string): AgentStreamSocket {
  return new WebSocket(url) as unknown as AgentStreamSocket
}

function defaultScheduleRetry(run: () => void, delayMs: number): () => void {
  const timer = window.setTimeout(run, delayMs)
  return () => window.clearTimeout(timer)
}

/**
 * Owns one Workspace event socket: it reconnects with backoff, recovers over
 * HTTP when the server reports a cursor gap, and never sends anything upstream
 * (the server closes a socket that does).
 */
export class AgentEventStream {
  private readonly options: AgentEventStreamOptions
  private readonly createSocket: (url: string) => AgentStreamSocket
  private readonly scheduleRetry: (run: () => void, delayMs: number) => () => void

  private socket: AgentStreamSocket | null = null
  private cancelRetry: (() => void) | null = null
  private cursorValue: number
  private attempt = 0
  // 连续收到 1008/resync 的次数；成功 ready 后清零。用来识别「恢复了游标却仍被要求
  // 重同步」的紧密循环。
  private resyncStreak = 0
  private closed = false
  private status: AgentStreamStatus = 'idle'

  constructor(options: AgentEventStreamOptions) {
    this.options = options
    this.createSocket = options.createSocket ?? defaultCreateSocket
    this.scheduleRetry = options.scheduleRetry ?? defaultScheduleRetry
    this.cursorValue = options.afterSequence
  }

  get cursor(): number {
    return this.cursorValue
  }

  /** Advance-only: a lower cursor would replay events the page already shows. */
  setCursor(cursor: number): void {
    if (cursor > this.cursorValue) this.cursorValue = cursor
  }

  start(): void {
    if (this.closed || this.socket) return
    this.open()
  }

  close(): void {
    this.closed = true
    this.cancelRetry?.()
    this.cancelRetry = null
    this.detach()
    this.setStatus('idle')
  }

  private open(): void {
    this.setStatus(this.attempt === 0 ? 'connecting' : 'reconnecting')

    const url = buildAgentStreamUrl(
      this.options.endpointUrl ?? resolveApiUrl(streamPath),
      {
        workspaceId: this.options.workspaceId,
        afterSequence: this.cursorValue,
      },
    )

    let socket: AgentStreamSocket
    try {
      socket = this.createSocket(url)
    } catch {
      this.retryLater()
      return
    }

    this.socket = socket
    socket.onmessage = (event) => this.handleMessage(event.data)
    socket.onclose = (event) => this.handleClose(event?.code ?? 1006)
    socket.onerror = () => {
      // A browser fires error immediately before close; close does the work.
    }
  }

  private detach(): void {
    const socket = this.socket
    this.socket = null
    if (!socket) return
    socket.onopen = null
    socket.onmessage = null
    socket.onclose = null
    socket.onerror = null
    try {
      socket.close()
    } catch {
      // Already closing; nothing left to release.
    }
  }

  private handleMessage(raw: unknown): void {
    const frame = parseAgentStreamFrame(raw)
    if (!frame) return

    if (frame.type === 'connection.ready') {
      this.attempt = 0
      this.resyncStreak = 0
      this.setStatus('open')
      return
    }
    if (frame.type === 'agent.event') {
      if (!shouldApplyStreamEvent(this.cursorValue, frame.event)) return
      this.options.onEvent(frame.event)
      this.cursorValue = frame.event.stream_sequence
      return
    }
    // A heartbeat only proves the socket is alive; its head_sequence is the
    // server's log head, not something this page has applied.
    if (frame.type === 'connection.heartbeat') {
      if (this.status !== 'open') this.setStatus('open')
    }
    // `connection.resync_required` needs no handling here: the server closes
    // with 1008 straight after, and the close path runs the recovery once.
  }

  private handleClose(code: number): void {
    this.socket = null
    if (this.closed) return

    const action = getAgentStreamCloseAction(code)
    if (action === 'unauthorized' || action === 'forbidden') {
      this.closed = true
      this.setStatus(action)
      return
    }
    if (action === 'stop') {
      this.closed = true
      this.setStatus('stopped')
      return
    }
    if (action === 'resync') {
      this.resyncStreak += 1
      void this.recoverThenReopen()
      return
    }
    this.retryLater()
  }

  private async recoverThenReopen(): Promise<void> {
    this.setStatus('recovering')
    const cursorBefore = this.cursorValue
    try {
      const recoveredCursor = await this.options.recover(this.cursorValue)
      if (this.closed) return
      this.setCursor(recoveredCursor)
      if (this.cursorValue <= cursorBefore || this.resyncStreak > 1) {
        // HTTP 恢复没能推进游标，或服务端连续第二次要求重同步：立刻重连只会再吃
        // 一次 1008，形成零延迟的紧密循环。按普通断线的指数退避等一等再试。
        this.retryLater()
        return
      }
      this.attempt = 0
      this.open()
    } catch {
      if (this.closed) return
      // Recovery failed; back off and let the next attempt try again rather
      // than reconnecting into the same gap.
      this.retryLater()
    }
  }

  private retryLater(): void {
    if (this.closed) return
    const delayMs = getAgentStreamRetryDelayMs(this.attempt)
    this.attempt += 1
    this.setStatus('reconnecting')
    this.cancelRetry?.()
    this.cancelRetry = this.scheduleRetry(() => {
      this.cancelRetry = null
      if (this.closed) return
      this.open()
    }, delayMs)
  }

  private setStatus(status: AgentStreamStatus): void {
    if (this.status === status) return
    this.status = status
    this.options.onStatusChange(status)
  }
}
