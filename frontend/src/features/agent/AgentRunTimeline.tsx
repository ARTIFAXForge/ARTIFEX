import { CirclePause, CirclePlay, CircleX } from 'lucide-react'
import {
  canCancelAgentRun,
  canPauseAgentRun,
  canResumeAgentRun,
  formatBudgetUsage,
  getAgentEventLabel,
  getAgentEventReason,
  getAgentRunStatusClassName,
  getAgentRunStatusLabel,
  isAgentRunTerminal,
} from './agentLogic'
import type { AgentRun, AgentRunEvent } from './types'

function formatEventTime(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleTimeString('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

export type AgentRunTimelineProps = {
  run: AgentRun
  events: AgentRunEvent[]
  isControlPending: boolean
  pollingStopped: boolean
  onControl: (action: 'pause' | 'resume' | 'cancel') => void
}

export function AgentRunTimeline({
  run,
  events,
  isControlPending,
  pollingStopped,
  onControl,
}: AgentRunTimelineProps) {
  return (
    <section className="agent-run" aria-label="Agent 运行">
      <header className="agent-run__head">
        <div>
          <p className="agent-run__purpose">{run.purpose}</p>
          <p className="agent-run__meta">
            <code>{run.run_id}</code>
            <span>{run.workflow_name} v{run.workflow_version}</span>
            <span>{formatBudgetUsage(run)}</span>
          </p>
        </div>
        <span
          className={`agent-run__status agent-run__status--${getAgentRunStatusClassName(run.status)}`}
        >
          {getAgentRunStatusLabel(run.status)}
        </span>
      </header>

      {run.status === 'waiting_decision' && (
        <p className="agent-run__notice" role="status">
          该运行正在等待人工决策。服务端尚未开放提交决策的接口，目前只能暂停或取消。
        </p>
      )}

      {run.status === 'waiting_input' && (
        <p className="agent-run__notice" role="status">
          该运行正在等待补充信息。服务端尚未开放补充输入的接口，目前只能暂停或取消。
        </p>
      )}

      {pollingStopped && (
        <p className="agent-run__notice agent-run__notice--warn" role="alert">
          连续多次读取失败，已暂停自动刷新。请稍后手动操作或重新发起任务。
        </p>
      )}

      {isAgentRunTerminal(run.status) && run.terminal_reason && (
        <p className="agent-run__notice" role="status">
          结束原因：{run.terminal_reason}
          {run.error_code ? `（${run.error_code}）` : ''}
        </p>
      )}

      <div className="agent-run__controls">
        <button
          type="button"
          disabled={!canPauseAgentRun(run) || isControlPending}
          onClick={() => onControl('pause')}
        >
          <CirclePause size={15} aria-hidden="true" />暂停
        </button>
        <button
          type="button"
          disabled={!canResumeAgentRun(run) || isControlPending}
          onClick={() => onControl('resume')}
        >
          <CirclePlay size={15} aria-hidden="true" />恢复
        </button>
        <button
          type="button"
          disabled={!canCancelAgentRun(run) || isControlPending}
          onClick={() => onControl('cancel')}
        >
          <CircleX size={15} aria-hidden="true" />取消
        </button>
      </div>

      <ol className="agent-run__timeline" aria-label="运行事件">
        {events.length === 0 && (
          <li className="agent-run__event agent-run__event--empty">
            <span>尚未收到运行事件。</span>
          </li>
        )}
        {events.map((event) => {
          const reason = getAgentEventReason(event)
          return (
            <li key={event.event_id} className="agent-run__event">
              <span className="agent-run__event-seq">#{event.sequence}</span>
              <div>
                <strong>{getAgentEventLabel(event.event_type)}</strong>
                {reason && <small>{reason}</small>}
              </div>
              <time dateTime={event.created_at}>
                {formatEventTime(event.created_at)}
              </time>
            </li>
          )
        })}
      </ol>

      <p className="agent-run__footnote">
        时间线只呈现服务端真实下发的运行事件；工具调用与思考过程的事件契约尚未提供，因此不做展示。
      </p>
    </section>
  )
}
