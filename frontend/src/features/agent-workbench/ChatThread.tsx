import {
  Fragment,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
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

export type ChatThreadProps = {
  sessionId: string | null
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

/** 用户那一轮：右对齐气泡，和网页版对话一致。 */
function UserTurn({ message }: { message: AgentMessage }) {
  const text = getAgentMessageText(message)
  if (!text) return null
  return (
    <div className="aw-turn aw-turn--user">
      <div className="aw-bubble">{text}</div>
      <span className="aw-turn__time">{formatClockTime(message.created_at)}</span>
    </div>
  )
}

/** Agent 那一轮的正文。没有气泡：长回答加了底色反而更难读。 */
function AgentTurn({ message }: { message: AgentMessage }) {
  const text = getAgentMessageText(message)
  if (!text) return null
  return (
    <div className="aw-turn aw-turn--agent">
      <span className="aw-turn__avatar" aria-hidden="true" />
      <div className="aw-answer">{text}</div>
    </div>
  )
}

/**
 * 一次工具调用。收起时只给服务端自己的摘要；展开后是事件流真正带回的字段。
 * 原始入参与工具输出按设计不出库，所以展开态明说这一点，而不是让读者以为丢了。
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

/** 运行中每秒走一次的秒表；跑完就停。 */
function useLiveElapsed(startedAt: string, isLive: boolean): string | null {
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (!isLive) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [isLive])

  const started = Date.parse(startedAt)
  if (!Number.isFinite(started)) return null
  return formatElapsed(now - started)
}

/**
 * Agent 干活的过程，折叠成对话里的一条。
 *
 * 展开态才是原来那条执行流：阶段、工具调用、预算。默认跟着运行状态走——跑着的
 * 时候展开（用户要看它到哪一步了），跑完自动收起（对话里该显眼的是结论）。
 * 一旦操作者自己点过，就以他的选择为准，不再被状态变化推来推去。
 */
function ActivityGroup({
  run,
  events,
}: {
  run: AgentRun
  events: AgentTimelineEvent[]
}) {
  const [picked, setPicked] = useState<boolean | null>(null)
  const rows = useMemo(
    () => deriveAgentPhaseRows(events, run.status),
    [events, run.status],
  )
  const calls = useMemo(() => deriveAgentToolCalls(events), [events])
  const done = countCompletedPhases(rows)
  const isLive = !isTerminalRunStatus(run.status)
  const elapsed = useLiveElapsed(run.created_at, isLive)
  const isOpen = picked ?? isLive

  const current = rows.find((row) => row.state === 'current')
  const headline = isLive
    ? `正在执行${current ? ` · ${current.label}` : ''}`
    : `已完成 ${done} / ${rows.length} 个阶段 · ${calls.length} 次工具调用`

  const limit = run.budget_limits.max_tool_calls
  const used = run.budget_usage.tool_calls
  const ratio = limit > 0 ? Math.min(1, used / limit) : 0

  return (
    <section
      className={`aw-activity${isOpen ? ' is-open' : ''}`}
      aria-label="Agent 执行过程"
    >
      <button
        className="aw-activity__head"
        type="button"
        aria-expanded={isOpen}
        onClick={() => setPicked(!isOpen)}
      >
        {isLive ? (
          <span className="aw-activity__pulse" aria-hidden="true" />
        ) : (
          <span className="aw-activity__check" aria-hidden="true">
            ✓
          </span>
        )}
        <span className="aw-activity__headline">{headline}</span>
        {elapsed && (
          <span className="aw-activity__elapsed" aria-hidden="true">
            {elapsed}
          </span>
        )}
        <span className="aw-activity__toggle">{isOpen ? '收起' : '展开'}</span>
      </button>

      {isOpen && (
        <div className="aw-activity__body">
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

          {calls.map((call) => (
            <ToolCard key={call.callId} call={call} />
          ))}

          <div className="aw-budget">
            <div className="aw-budget__track">
              <div
                className="aw-budget__fill"
                style={{ width: `${Math.round(ratio * 100)}%` }}
              />
            </div>
            <span className="aw-budget__label">
              工具 {used} / {limit}
            </span>
          </div>
        </div>
      )}
    </section>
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
      className="aw-prompt"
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
 * 一次 R2 操作的人工审批。提交的决定绑定这里展示的 Action 版本与摘要，
 * 所以内容一变旧审批就失效，不会悄悄批准另一件事。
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
      <section className="aw-prompt" aria-label="Agent 操作审批">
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
    <section className="aw-prompt" aria-label="Agent 操作审批">
      <div className="aw-sectionhead">
        <span className="aw-prompt__title">
          {isPending ? '确认 Agent 即将执行的操作' : 'Agent 操作审批结果'}
        </span>
        <span className="aw-sectionhead__rule" aria-hidden="true" />
        <span className="aw-statuschip">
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

/** 空态。这里同时是「逐步确认」这条硬约束唯一还写着的地方。 */
function ThreadGreeting() {
  return (
    <div className="aw-greeting">
      <span className="aw-greeting__mark" aria-hidden="true" />
      <h1 className="aw-greeting__title">今天想让 Agent 做什么？</h1>
      <p className="aw-greeting__lead">
        {'用一句话描述任务，Agent 会先规划再执行。每一步的工具调用都记录在这条对话里，高风险操作会停下来等你确认。'}
      </p>
    </div>
  )
}

function scrollThreadToBottom(node: HTMLDivElement | null): void {
  if (!node) return
  node.scrollTop = node.scrollHeight
}

export function ChatThread({
  sessionId,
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
}: ChatThreadProps) {
  const threadRef = useRef<HTMLDivElement>(null)
  const shouldFollowRef = useRef(true)
  const previousConversationRef = useRef<string | null>(null)
  const visibleMessages = messages.filter((message) => (
    message.message_type === 'user_message'
    || message.message_type === 'assistant_message'
  ))
  const activityAnchorId = run
    ? visibleMessages.find((message) => (
        message.run_id === run.run_id && message.message_type === 'user_message'
      ))?.message_id ?? null
    : null

  const conversationKey = `${sessionId ?? 'empty'}:${run?.run_id ?? 'none'}`
  const latestMessageId = visibleMessages.at(-1)?.message_id ?? null
  const pendingInputKey = pendingInput
    ? `${pendingInput.pending_input_id}:${pendingInput.pending_input_version}`
    : null
  const actionKey = action
    ? `${action.action_id}:${action.action_version}:${action.status}`
    : null

  // A newly selected conversation or newly-created Run starts at its latest
  // turn. Subsequent updates only follow while the reader remains near the
  // bottom, so inspecting earlier context is never yanked away by the stream.
  useLayoutEffect(() => {
    if (previousConversationRef.current === conversationKey) return
    previousConversationRef.current = conversationKey
    shouldFollowRef.current = true
    scrollThreadToBottom(threadRef.current)
  }, [conversationKey])

  useLayoutEffect(() => {
    if (!shouldFollowRef.current) return
    scrollThreadToBottom(threadRef.current)
  }, [
    actionKey,
    error,
    events.length,
    isRestoring,
    latestMessageId,
    pendingInputKey,
    run?.status,
    streamStatus,
    visibleMessages.length,
  ])

  return (
    <div
      ref={threadRef}
      className="aw-thread"
      role="log"
      aria-live="polite"
      aria-relevant="additions text"
      onScroll={(event) => {
        const node = event.currentTarget
        const distanceFromBottom = node.scrollHeight - node.scrollTop - node.clientHeight
        shouldFollowRef.current = distanceFromBottom <= 72
      }}
    >
      <div className="aw-thread__column">
        {isAgentStreamDegraded(streamStatus) && (
          <div className="aw-notice aw-notice--error" role="alert">
            <span className="aw-notice__title">
              {getAgentStreamStatusLabel(streamStatus)}
            </span>
            <span>恢复连接前，页面上的状态可能不是最新的。</span>
          </div>
        )}

        {error && (
          <div className="aw-notice aw-notice--error" role="alert">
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
          <div className="aw-skeleton__stack" aria-hidden="true">
            <div className="aw-skeleton aw-skeleton--card" />
            <div className="aw-skeleton aw-skeleton--line" />
          </div>
        )}

        {!run && visibleMessages.length === 0 && !isRestoring && <ThreadGreeting />}

        {visibleMessages.map((message) => (
          <Fragment key={message.message_id}>
            {message.message_type === 'user_message'
              ? <UserTurn message={message} />
              : <AgentTurn message={message} />}
            {run && message.message_id === activityAnchorId && (
              <ActivityGroup run={run} events={events} />
            )}
          </Fragment>
        ))}

        {run && activityAnchorId === null && <ActivityGroup run={run} events={events} />}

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
          <div className="aw-notice" role="status">
            <span>该运行正在等待补充信息，问题还没送达。稍候片刻，或刷新页面重新读取。</span>
          </div>
        )}

        {run && isTerminalRunStatus(run.status) && run.terminal_reason && (
          <div className="aw-notice" role="status">
            <span>结束原因：{run.terminal_reason}</span>
          </div>
        )}
      </div>
    </div>
  )
}
