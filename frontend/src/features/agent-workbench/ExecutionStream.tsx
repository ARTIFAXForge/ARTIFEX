import { useEffect, useMemo, useState } from 'react'
import {
  getAgentActionStatusLabel,
  getAgentActionSummaryRows,
  getAgentActionToolLabel,
  getAgentMessageText,
  getAgentStreamStatusLabel,
  isAgentStreamDegraded,
} from '../agent/agentLogic'
import type {
  AgentAction,
  AgentMessage,
  AgentPendingInput,
  AgentRun,
  AgentStreamStatus,
  AgentTimelineEvent,
} from '../agent/types'
import {
  countCompletedPhases,
  deriveAgentPhaseRows,
  deriveAgentToolCalls,
  formatClockTime,
  formatElapsed,
  formatToolDuration,
  getAgentToolCallStatusLabel,
  getAgentToolLabel,
  isTerminalRunStatus,
  type AgentToolCall,
} from './workbenchLogic'

export type ExecutionStreamProps = {
  run: AgentRun | null
  events: AgentTimelineEvent[]
  messages: AgentMessage[]
  pendingInput: AgentPendingInput | null
  action: AgentAction | null
  answerErrors: Record<string, string>
  actionError: string | null
  error: string | null
  streamStatus: AgentStreamStatus
  isRestoring: boolean
  isAnswering: boolean
  isActionLoading: boolean
  isDecidingAction: boolean
  onAnswer: (answers: Record<string, string>) => void
  onDecideAction: (outcome: 'approve' | 'deny', reason?: string) => void
  onDismissError: () => void
}

function UserCommandCard({ message }: { message: AgentMessage }) {
  const text = getAgentMessageText(message)
  return (
    <div className="aw-usercard aw-stream__block">
      <span className="aw-label-mono">
        你 · {formatClockTime(message.created_at)}
      </span>
      {text && <span className="aw-usercard__text">{text}</span>}
    </div>
  )
}

function ConclusionBlock({ message }: { message: AgentMessage }) {
  const text = getAgentMessageText(message)
  if (!text) return null
  return (
    <div className="aw-conclusion aw-stream__block">
      <span className="aw-label-mono">AGENT</span>
      <span className="aw-conclusion__text">{text}</span>
    </div>
  )
}

function PhaseBlock({
  events,
  run,
}: {
  events: AgentTimelineEvent[]
  run: AgentRun | null
}) {
  const rows = useMemo(
    () => deriveAgentPhaseRows(events, run?.status ?? null),
    [events, run?.status],
  )
  const done = countCompletedPhases(rows)

  return (
    <section className="aw-phases aw-stream__block" aria-label="执行阶段">
      <div className="aw-sectionhead">
        <span className="aw-label-mono">执行阶段</span>
        <span className="aw-sectionhead__rule" aria-hidden="true" />
        <span className="aw-sectionhead__count">
          {done} / {rows.length}
        </span>
      </div>
      <div className="aw-phases__list">
        {rows.map((row) => (
          <div className={`aw-phase aw-phase--${row.state}`} key={row.phase}>
            <span className="aw-phase__marker" aria-hidden="true">
              {row.state === 'done' ? (
                '✓'
              ) : row.state === 'failed' ? (
                <span className="aw-phase__dot aw-phase__dot--failed" />
              ) : row.state === 'current' ? (
                <span className="aw-phase__dot aw-phase__dot--current" />
              ) : (
                <span className="aw-phase__dot aw-phase__dot--pending" />
              )}
            </span>
            <span className="aw-phase__text" title={row.summary ?? row.label}>
              {row.summary ? `${row.label} · ${row.summary}` : row.label}
            </span>
          </div>
        ))}
      </div>
    </section>
  )
}

/**
 * One tool call. Collapsed shows only the server's own summary; expanding
 * reveals the fields the event stream actually carries. Raw arguments and raw
 * tool output are stripped server-side by design, so the expanded card says so
 * rather than leaving the reader to assume they were lost.
 */
function ToolCard({ call }: { call: AgentToolCall }) {
  const [isOpen, setIsOpen] = useState(false)
  const isRunning = call.status === null || call.status === 'started'
  const isError =
    call.status === 'failed' ||
    call.status === 'denied' ||
    call.status === 'invalid'
  const duration = formatToolDuration(call.durationMs)

  return (
    <div
      className={[
        'aw-toolcard',
        'aw-stream__block',
        isOpen ? 'is-open' : '',
        isError ? 'aw-toolcard--error' : '',
      ]
        .filter(Boolean)
        .join(' ')}
    >
      <button
        className="aw-toolcard__head"
        type="button"
        aria-expanded={isOpen}
        onClick={() => setIsOpen((value) => !value)}
      >
        <span
          className={`aw-toolcard__diamond${isRunning ? ' aw-toolcard__diamond--running' : ''}`}
          aria-hidden="true"
        />
        <span className="aw-toolcard__name">
          {call.toolName}
          {call.toolVersion ? `@${call.toolVersion}` : ''}
        </span>
        <span className="aw-toolcard__spacer" />
        {!isOpen && call.summary && (
          <span className="aw-toolcard__summary" title={call.summary}>
            {call.summary}
          </span>
        )}
        {duration && <span className="aw-toolcard__summary">{duration}</span>}
        <span className="aw-toolcard__toggle">{isOpen ? '收起' : '展开'}</span>
      </button>

      {isOpen && (
        <div className="aw-toolcard__body">
          <div className="aw-toolcard__row">
            <span>工具</span>
            <span>{getAgentToolLabel(call.toolName)}</span>
          </div>
          <div className="aw-toolcard__row">
            <span>状态</span>
            <span>{getAgentToolCallStatusLabel(call.status)}</span>
          </div>
          {call.riskLevel !== null && (
            <div className="aw-toolcard__row">
              <span>风险层级</span>
              <span>R{call.riskLevel}</span>
            </div>
          )}
          {duration && (
            <div className="aw-toolcard__row">
              <span>耗时</span>
              <span>{duration}</span>
            </div>
          )}
          {call.resultKeys.length > 0 && (
            <div className="aw-toolcard__row">
              <span>结果字段</span>
              <span>{call.resultKeys.join(' · ')}</span>
            </div>
          )}
          {call.errorCode && (
            <div className="aw-toolcard__row">
              <span>错误码</span>
              <span>{call.errorCode}</span>
            </div>
          )}
          <div className="aw-toolcard__rule" aria-hidden="true" />
          <div className="aw-toolcard__row">
            <span>调用 ID</span>
            <span>{call.callId}</span>
          </div>
          {call.inputDigest && (
            <div className="aw-toolcard__row">
              <span>入参摘要</span>
              <span>{call.inputDigest.slice(0, 16)}…</span>
            </div>
          )}
          {call.outputDigest && (
            <div className="aw-toolcard__row">
              <span>结果摘要</span>
              <span>{call.outputDigest.slice(0, 16)}…</span>
            </div>
          )}
          <p className="aw-toolcard__note">
            事件流按安全投影下发：原始入参与结果正文不出库，这里给出的是可校验的
            SHA-256 摘要与结果字段名。
          </p>
        </div>
      )}
    </div>
  )
}

function InputRequestForm({
  pendingInput,
  answerErrors,
  isAnswering,
  onAnswer,
}: {
  pendingInput: AgentPendingInput
  answerErrors: Record<string, string>
  isAnswering: boolean
  onAnswer: (answers: Record<string, string>) => void
}) {
  const [answers, setAnswers] = useState<Record<string, string>>({})

  return (
    <form
      className="aw-prompt aw-stream__block"
      aria-label="Agent 追问"
      onSubmit={(event) => {
        event.preventDefault()
        onAnswer(answers)
      }}
    >
      <span className="aw-prompt__title">Agent 需要你补充信息</span>
      {pendingInput.questions.map((question) => {
        const error = answerErrors[question.question_id]
        const errorId = `aw-answer-error-${question.question_id}`
        return (
          <label className="aw-field" key={question.question_id}>
            <span className="aw-field__label">{question.prompt}</span>
            {question.options.length > 0 ? (
              <select
                value={answers[question.question_id] ?? ''}
                disabled={isAnswering}
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? errorId : undefined}
                onChange={(event) =>
                  setAnswers((current) => ({
                    ...current,
                    [question.question_id]: event.target.value,
                  }))
                }
              >
                <option value="">请选择</option>
                {question.options.map((option) => (
                  <option key={option} value={option}>
                    {option}
                  </option>
                ))}
              </select>
            ) : (
              <textarea
                rows={2}
                value={answers[question.question_id] ?? ''}
                disabled={isAnswering}
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? errorId : undefined}
                onChange={(event) =>
                  setAnswers((current) => ({
                    ...current,
                    [question.question_id]: event.target.value,
                  }))
                }
              />
            )}
            {error && (
              <span className="aw-field__error" id={errorId}>
                {error}
              </span>
            )}
          </label>
        )
      })}
      <div className="aw-actionrow">
        <button className="aw-btn aw-btn--primary" type="submit" disabled={isAnswering}>
          {isAnswering ? '提交中…' : '提交回答'}
        </button>
      </div>
    </form>
  )
}

/**
 * Human approval for one R2 action. The submitted decision is bound to the
 * exact action version and digest shown here, so a changed action invalidates
 * this card rather than silently approving something else.
 */
function ActionApprovalCard({
  action,
  isLoading,
  isDeciding,
  error,
  onDecide,
}: {
  action: AgentAction | null
  isLoading: boolean
  isDeciding: boolean
  error: string | null
  onDecide: (outcome: 'approve' | 'deny', reason?: string) => void
}) {
  const [reason, setReason] = useState('')
  const rows = useMemo(
    () => (action ? getAgentActionSummaryRows(action) : []),
    [action],
  )

  if (!action) {
    return (
      <section className="aw-prompt aw-stream__block" aria-label="Agent 操作审批">
        <span className="aw-prompt__title">Agent 正在请求操作审批</span>
        <span className="aw-prompt__hint" role={error ? 'alert' : 'status'}>
          {error ??
            (isLoading
              ? '正在读取服务端生成的脱敏操作摘要…'
              : '审批信息还没送达。稍候片刻，或刷新页面重新读取。')}
        </span>
      </section>
    )
  }

  const isPending = action.status === 'waiting_decision'

  return (
    <section className="aw-prompt aw-stream__block" aria-label="Agent 操作审批">
      <div className="aw-sectionhead">
        <span className="aw-prompt__title">
          {isPending ? '确认 Agent 即将执行的操作' : 'Agent 操作审批结果'}
        </span>
        <span className="aw-sectionhead__rule" aria-hidden="true" />
        <span className="aw-statuschip aw-statuschip--solid">
          R{action.risk_level} · {getAgentActionStatusLabel(action.status)}
        </span>
      </div>

      <div className="aw-toolcard__body" style={{ padding: 0 }}>
        <div className="aw-toolcard__row">
          <span>工具</span>
          <span>
            {getAgentActionToolLabel(action.tool_name)} · {action.tool_name}@
            {action.tool_version}
          </span>
        </div>
        {rows.map((row) => (
          <div className="aw-toolcard__row" key={row.key}>
            <span>{row.label}</span>
            <span>{row.value}</span>
          </div>
        ))}
      </div>

      <span className="aw-prompt__hint">
        审批绑定 Action v{action.action_version} 与摘要{' '}
        {action.action_digest.slice(0, 12)}…；内容变化后旧审批不会生效。
      </span>

      {isPending ? (
        <>
          <label className="aw-field">
            <span className="aw-field__label">审批说明（可选）</span>
            <textarea
              rows={2}
              maxLength={1000}
              value={reason}
              disabled={isDeciding}
              placeholder="记录批准或拒绝的原因"
              onChange={(event) => setReason(event.target.value)}
            />
          </label>
          {error && (
            <span className="aw-field__error" role="alert">
              {error}
            </span>
          )}
          <div className="aw-actionrow">
            <button
              className="aw-btn"
              type="button"
              disabled={isDeciding}
              onClick={() => onDecide('deny', reason)}
            >
              {isDeciding ? '提交中…' : '拒绝操作'}
            </button>
            <button
              className="aw-btn aw-btn--primary"
              type="button"
              disabled={isDeciding}
              onClick={() => onDecide('approve', reason)}
            >
              {isDeciding ? '提交中…' : '批准并继续'}
            </button>
          </div>
        </>
      ) : (
        <span className="aw-prompt__hint" role="status">
          {action.current_decision_outcome === 'approve'
            ? '该操作已批准，运行已交回后端继续执行。'
            : action.current_decision_outcome === 'deny'
              ? '该操作已拒绝，运行已交回后端继续处理拒绝结果。'
              : `当前操作状态：${getAgentActionStatusLabel(action.status)}。`}
        </span>
      )}
    </section>
  )
}

function ProgressRow({ run }: { run: AgentRun }) {
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])

  const started = Date.parse(run.created_at)
  const elapsed = Number.isFinite(started) ? formatElapsed(now - started) : null
  const limit = run.budget_limits.max_tool_calls
  const used = run.budget_usage.tool_calls
  const ratio = limit > 0 ? Math.min(1, used / limit) : 0

  return (
    <div className="aw-progressrow aw-stream__block">
      <span className="aw-progressrow__dot" aria-hidden="true" />
      <div className="aw-progressrow__track">
        <div
          className="aw-progressrow__fill"
          style={{ width: `${Math.round(ratio * 100)}%` }}
        />
      </div>
      <span className="aw-progressrow__label">
        工具 {used} / {limit}
        {elapsed ? ` · ${elapsed}` : ''}
      </span>
    </div>
  )
}

export function ExecutionStream({
  run,
  events,
  messages,
  pendingInput,
  action,
  answerErrors,
  actionError,
  error,
  streamStatus,
  isRestoring,
  isAnswering,
  isActionLoading,
  isDecidingAction,
  onAnswer,
  onDecideAction,
  onDismissError,
}: ExecutionStreamProps) {
  const toolCalls = useMemo(() => deriveAgentToolCalls(events), [events])
  const userMessages = messages.filter(
    (message) => message.message_type === 'user_message',
  )
  const assistantMessages = messages.filter(
    (message) => message.message_type === 'assistant_message',
  )
  const isLive = run !== null && !isTerminalRunStatus(run.status)

  return (
    <div className="aw-stream__scroll">
      {isAgentStreamDegraded(streamStatus) && (
        <div className="aw-notice aw-notice--error aw-stream__block" role="alert">
          <span className="aw-notice__title">
            {getAgentStreamStatusLabel(streamStatus)}
          </span>
          <span>恢复连接前，页面上的状态可能不是最新的。</span>
        </div>
      )}

      {error && (
        <div className="aw-notice aw-notice--error aw-stream__block" role="alert">
          <span className="aw-notice__title">操作失败</span>
          <span>{error}</span>
          <div className="aw-actionrow">
            <button
              className="aw-btn aw-btn--small"
              type="button"
              onClick={onDismissError}
            >
              知道了
            </button>
          </div>
        </div>
      )}

      {isRestoring && (
        <div className="aw-skeleton__stack aw-stream__block" aria-hidden="true">
          <div className="aw-skeleton aw-skeleton--card" />
          <div className="aw-skeleton aw-skeleton--line" />
        </div>
      )}

      {!run && !isRestoring && (
        <div className="aw-empty aw-stream__block">
          <span className="aw-empty__text">
            还没有运行中的任务。在下方下达一条指令，Agent 会先规划再执行，
            每一步的工具调用与证据都会落在这条执行流里。
          </span>
        </div>
      )}

      {userMessages.map((message) => (
        <UserCommandCard key={message.message_id} message={message} />
      ))}

      {run && <PhaseBlock events={events} run={run} />}

      {toolCalls.map((call) => (
        <ToolCard key={call.callId} call={call} />
      ))}

      {assistantMessages.map((message) => (
        <ConclusionBlock key={message.message_id} message={message} />
      ))}

      {(run?.status === 'waiting_decision' || action) && (
        <ActionApprovalCard
          key={
            action
              ? `${action.action_id}:${action.action_version}`
              : `${run?.pending_action_id ?? 'pending'}:${run?.pending_action_version ?? 0}`
          }
          action={action}
          isLoading={isActionLoading}
          isDeciding={isDecidingAction}
          error={actionError}
          onDecide={onDecideAction}
        />
      )}

      {pendingInput && (
        <InputRequestForm
          key={`${pendingInput.pending_input_id}:${pendingInput.pending_input_version}`}
          pendingInput={pendingInput}
          answerErrors={answerErrors}
          isAnswering={isAnswering}
          onAnswer={onAnswer}
        />
      )}

      {run?.status === 'waiting_input' && !pendingInput && (
        <div className="aw-notice aw-stream__block" role="status">
          <span>该运行正在等待补充信息，问题还没送达。稍候片刻，或刷新页面重新读取。</span>
        </div>
      )}

      {run && isTerminalRunStatus(run.status) && run.terminal_reason && (
        <div className="aw-notice aw-stream__block" role="status">
          <span>结束原因：{run.terminal_reason}</span>
        </div>
      )}

      {isLive && run && <ProgressRow run={run} />}
    </div>
  )
}
