import { useMemo, useState } from 'react'
import {
  Activity,
  Braces,
  CheckCircle2,
  Clock3,
  FileJson2,
  Gauge,
  Route,
  ShieldAlert,
  Sparkles,
  SquareTerminal,
} from 'lucide-react'
import { getAgentRunStatusLabel } from '../agent/agentLogic'
import type {
  AgentRun,
  AgentRunEventType,
  AgentTimelineEvent,
} from '../agent/types'
import { formatClockTime } from './workbenchLogic'

export type TrajectoryViewProps = {
  run: AgentRun | null
  events: AgentTimelineEvent[]
}

type InspectorTab = 'summary' | 'payload' | 'timing'
type EventTone = 'neutral' | 'active' | 'tool' | 'human' | 'success' | 'danger'

const eventLabels: Record<AgentRunEventType, string> = {
  'run.created': '创建运行',
  'run.started': '开始执行',
  'run.progress': '进度更新',
  'run.tool_called': '调用工具',
  'run.tool_result': '工具返回',
  'run.retry_scheduled': '安排重试',
  'run.input_requested': '请求补充信息',
  'run.input_received': '收到补充信息',
  'run.action_requested': '请求操作审批',
  'run.action_decided': '操作已裁决',
  'run.tool_succeeded': '工具执行成功',
  'run.tool_failed': '工具执行失败',
  'run.pause_requested': '请求暂停',
  'run.pause_cancelled': '取消暂停',
  'run.paused': '运行已暂停',
  'run.resumed': '恢复运行',
  'run.cancel_requested': '请求取消',
  'run.cancelled': '运行已取消',
  'run.completed': '运行完成',
  'run.failed': '运行失败',
  'run.manual_repair': '转人工修复',
  'run.manual_repair_summary': '人工修复摘要',
}

function readPayloadString(
  payload: Record<string, unknown>,
  keys: string[],
): string | null {
  for (const key of keys) {
    const value = payload[key]
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return null
}

function eventSummary(event: AgentTimelineEvent): string {
  const explicit = readPayloadString(event.payload, [
    'summary',
    'message',
    'reason',
    'terminal_reason',
  ])
  if (explicit) return explicit

  const tool = readPayloadString(event.payload, ['tool_name'])
  if (tool) {
    const status = readPayloadString(event.payload, ['status'])
    return status ? `${tool} · ${status}` : tool
  }

  const phase = readPayloadString(event.payload, ['phase'])
  if (phase) return `进入 ${phase} 阶段`

  return eventLabels[event.event_type] ?? event.event_type
}

function eventTone(event: AgentTimelineEvent): EventTone {
  if (
    event.event_type === 'run.failed' ||
    event.event_type === 'run.tool_failed' ||
    event.event_type === 'run.manual_repair'
  ) {
    return 'danger'
  }
  if (
    event.event_type === 'run.completed' ||
    event.event_type === 'run.tool_succeeded'
  ) {
    return 'success'
  }
  if (
    event.event_type === 'run.input_requested' ||
    event.event_type === 'run.action_requested' ||
    event.event_type === 'run.action_decided'
  ) {
    return 'human'
  }
  if (
    event.event_type === 'run.tool_called' ||
    event.event_type === 'run.tool_result'
  ) {
    return 'tool'
  }
  if (
    event.event_type === 'run.started' ||
    event.event_type === 'run.progress' ||
    event.event_type === 'run.resumed'
  ) {
    return 'active'
  }
  return 'neutral'
}

function EventGlyph({ tone }: { tone: EventTone }) {
  if (tone === 'tool') return <SquareTerminal aria-hidden="true" />
  if (tone === 'human') return <ShieldAlert aria-hidden="true" />
  if (tone === 'success') return <CheckCircle2 aria-hidden="true" />
  if (tone === 'danger') return <Activity aria-hidden="true" />
  if (tone === 'active') return <Sparkles aria-hidden="true" />
  return <Route aria-hidden="true" />
}

function payloadRows(payload: Record<string, unknown>) {
  return Object.entries(payload).filter(([, value]) => value !== undefined)
}

function renderCompactValue(value: unknown): string {
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  if (value === null) return 'null'
  return JSON.stringify(value)
}

export function TrajectoryView({ run, events }: TrajectoryViewProps) {
  const orderedEvents = useMemo(
    () => [...events].sort((left, right) => left.sequence - right.sequence),
    [events],
  )
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null)
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('summary')

  const selectedEvent =
    orderedEvents.find((event) => event.event_id === selectedEventId) ??
    orderedEvents.at(-1) ??
    null

  if (!run) {
    return (
      <section className="aw-trajectory aw-trajectory--empty" aria-label="运行轨迹">
        <span className="aw-trajectory-empty__icon" aria-hidden="true">
          <Route />
        </span>
        <h2>还没有运行轨迹</h2>
        <p>发送一条指令后，规划、工具调用、审批与结果会按事件顺序记录在这里。</p>
      </section>
    )
  }

  const maxToolCalls = run.budget_limits.max_tool_calls
  const usedToolCalls = run.budget_usage.tool_calls
  const toolRatio =
    maxToolCalls > 0 ? Math.min(100, Math.round((usedToolCalls / maxToolCalls) * 100)) : 0

  return (
    <section className="aw-trajectory" aria-label="运行轨迹">
      <header className="aw-trajectory__overview">
        <div className="aw-trajectory__heading">
          <span className="aw-trajectory__heading-icon" aria-hidden="true">
            <Route />
          </span>
          <div>
            <strong>运行轨迹</strong>
            <span>事件只追加记录 · 当前共 {orderedEvents.length} 条</span>
          </div>
        </div>
        <div className="aw-trajectory__facts">
          <span>{getAgentRunStatusLabel(run.status)}</span>
          <span>Run #{run.run_id.slice(-8)}</span>
          <span>序列 {run.last_event_sequence}</span>
        </div>
      </header>

      <div className="aw-trajectory__event-rail" aria-label="事件时间轴">
        <div className="aw-trajectory__rail-line" aria-hidden="true" />
        {orderedEvents.map((event) => {
          const tone = eventTone(event)
          const isSelected = event.event_id === selectedEvent?.event_id
          return (
            <button
              key={event.event_id}
              className={`aw-trajectory__rail-node aw-trajectory__rail-node--${tone}${isSelected ? ' is-selected' : ''}`}
              type="button"
              aria-label={`${event.sequence} · ${eventLabels[event.event_type]}`}
              aria-pressed={isSelected}
              title={`${formatClockTime(event.occurred_at)} · ${eventLabels[event.event_type]}`}
              onClick={() => setSelectedEventId(event.event_id)}
            >
              <span aria-hidden="true" />
            </button>
          )
        })}
      </div>

      <div className="aw-trajectory__body">
        <div className="aw-trajectory__stream">
          <div className="aw-trajectory__run-card">
            <div>
              <span className="aw-kicker">RUN CONTEXT</span>
              <strong>{run.purpose}</strong>
              <span>
                {run.workflow_name}@{run.workflow_version}
                {run.effective_model ? ` · ${run.effective_model}` : ''}
                {run.effective_reasoning_effort
                  ? ` · ${run.effective_reasoning_effort}`
                  : ''}
              </span>
            </div>
            <div className="aw-trajectory__budget" aria-label={`工具预算 ${usedToolCalls} / ${maxToolCalls}`}>
              <Gauge aria-hidden="true" />
              <span>工具 {usedToolCalls} / {maxToolCalls}</span>
              <span className="aw-trajectory__budget-track" aria-hidden="true">
                <span style={{ width: `${toolRatio}%` }} />
              </span>
            </div>
          </div>

          <div className="aw-event-list" role="list" aria-label="运行事件">
            {orderedEvents.length === 0 && (
              <div className="aw-event-list__empty">事件流正在建立，稍候会在这里出现。</div>
            )}
            {orderedEvents.map((event) => {
              const tone = eventTone(event)
              const isSelected = event.event_id === selectedEvent?.event_id
              return (
                <button
                  key={event.event_id}
                  type="button"
                  role="listitem"
                  className={`aw-event-row aw-event-row--${tone}${isSelected ? ' is-selected' : ''}`}
                  aria-current={isSelected ? 'true' : undefined}
                  onClick={() => setSelectedEventId(event.event_id)}
                >
                  <span className="aw-event-row__sequence">{String(event.sequence).padStart(2, '0')}</span>
                  <span className="aw-event-row__glyph">
                    <EventGlyph tone={tone} />
                  </span>
                  <span className="aw-event-row__copy">
                    <strong>{eventLabels[event.event_type] ?? event.event_type}</strong>
                    <span>{eventSummary(event)}</span>
                  </span>
                  <time dateTime={event.occurred_at}>{formatClockTime(event.occurred_at)}</time>
                </button>
              )
            })}
          </div>
        </div>

        <aside className="aw-inspector" aria-label="事件检查器">
          <div className="aw-inspector__head">
            <div>
              <span className="aw-kicker">EVENT INSPECTOR</span>
              <strong>
                {selectedEvent
                  ? eventLabels[selectedEvent.event_type] ?? selectedEvent.event_type
                  : '等待事件'}
              </strong>
            </div>
            {selectedEvent && (
              <span className="aw-inspector__sequence">#{selectedEvent.sequence}</span>
            )}
          </div>

          <div className="aw-inspector__tabs" role="tablist" aria-label="事件详情">
            {(
              [
                ['summary', '摘要', Braces],
                ['payload', '载荷', FileJson2],
                ['timing', '时序', Clock3],
              ] as const
            ).map(([id, label, Icon]) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={inspectorTab === id}
                className={inspectorTab === id ? 'is-selected' : undefined}
                onClick={() => setInspectorTab(id)}
              >
                <Icon aria-hidden="true" />
                {label}
              </button>
            ))}
          </div>

          <div className="aw-inspector__content">
            {!selectedEvent && <p className="aw-inspector__empty">选择一个事件查看详情。</p>}

            {selectedEvent && inspectorTab === 'summary' && (
              <div className="aw-inspector__summary">
                <p>{eventSummary(selectedEvent)}</p>
                <dl>
                  <div>
                    <dt>事件类型</dt>
                    <dd>{selectedEvent.event_type}</dd>
                  </div>
                  <div>
                    <dt>运行序列</dt>
                    <dd>{selectedEvent.sequence}</dd>
                  </div>
                  <div>
                    <dt>工作区序列</dt>
                    <dd>{selectedEvent.stream_sequence}</dd>
                  </div>
                </dl>
                {payloadRows(selectedEvent.payload).length > 0 && (
                  <div className="aw-inspector__fields">
                    {payloadRows(selectedEvent.payload).slice(0, 8).map(([key, value]) => (
                      <div key={key}>
                        <span>{key}</span>
                        <code>{renderCompactValue(value)}</code>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {selectedEvent && inspectorTab === 'payload' && (
              <pre className="aw-inspector__json">
                {JSON.stringify(selectedEvent.payload, null, 2)}
              </pre>
            )}

            {selectedEvent && inspectorTab === 'timing' && (
              <dl className="aw-inspector__timing">
                <div>
                  <dt>发生时间</dt>
                  <dd>{new Date(selectedEvent.occurred_at).toLocaleString('zh-CN')}</dd>
                </div>
                <div>
                  <dt>事件 ID</dt>
                  <dd>{selectedEvent.event_id}</dd>
                </div>
                <div>
                  <dt>运行 ID</dt>
                  <dd>{selectedEvent.run_id}</dd>
                </div>
              </dl>
            )}
          </div>
        </aside>
      </div>
    </section>
  )
}
