import { useState } from 'react'
import {
  CirclePause,
  CirclePlay,
  CircleX,
  SendHorizontal,
  ShieldCheck,
  ShieldX,
} from 'lucide-react'
import {
  canCancelAgentRun,
  canPauseAgentRun,
  canResumeAgentRun,
  formatBudgetUsage,
  getAgentAnswers,
  getAgentEventLabel,
  getAgentEventReason,
  getAgentMessageText,
  getAgentRunStatusClassName,
  getAgentRunStatusLabel,
  getAgentStreamStatusLabel,
  isAgentRunTerminal,
  isAgentStreamDegraded,
} from './agentLogic'
import type {
  AgentAction,
  AgentMessage,
  AgentPendingInput,
  AgentRun,
  AgentStreamStatus,
  AgentTimelineEvent,
} from './types'

const actionStatusLabels: Record<AgentAction['status'], string> = {
  waiting_decision: '等待决策',
  approved: '已批准，等待执行',
  denied: '已拒绝',
  executing: '执行中',
  succeeded: '执行成功',
  failed: '执行失败',
  invalidated: '已失效',
  manual_repair: '需人工修复',
}

function actionRiskLabel(level: number): string {
  return `R${level} ${level === 0 ? '只读' : level === 1 ? '低副作用' : level === 2 ? '外部副作用' : '高风险'}`
}

function formatEventTime(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleTimeString('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

const messageRoleLabels: Record<string, string> = {
  user: '你',
  assistant: 'Agent',
  system: '系统',
}

function AgentMessageItem({ message }: { message: AgentMessage }) {
  const text = getAgentMessageText(message)
  const answers = getAgentAnswers(message)

  return (
    <li className={`agent-run__message agent-run__message--${message.role}`}>
      <span className="agent-run__message-role">
        {messageRoleLabels[message.role] ?? message.role}
      </span>
      <div className="agent-run__message-body">
        {text && <p>{text}</p>}
        {message.message_type === 'input_response' && (
          <dl className="agent-run__answers">
            {Object.entries(answers).map(([questionId, value]) => (
              <div key={questionId}>
                <dt>{questionId}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        )}
        {!text && message.message_type === 'input_request' && (
          <p className="agent-run__message-hint">Agent 提出了新的问题。</p>
        )}
      </div>
      <time dateTime={message.created_at}>
        {formatEventTime(message.created_at)}
      </time>
    </li>
  )
}

type AgentInputRequestFormProps = {
  pendingInput: AgentPendingInput
  answerErrors: Record<string, string>
  isAnswering: boolean
  onAnswer: (answers: Record<string, string>) => void
}

function AgentInputRequestForm({
  pendingInput,
  answerErrors,
  isAnswering,
  onAnswer,
}: AgentInputRequestFormProps) {
  const [answers, setAnswers] = useState<Record<string, string>>({})

  return (
    <form
      className="agent-run__input-request"
      aria-label="Agent 追问"
      onSubmit={(event) => {
        event.preventDefault()
        onAnswer(answers)
      }}
    >
      <p className="agent-run__input-title">Agent 需要你补充信息</p>
      {pendingInput.questions.map((question) => {
        const errorId = `agent-answer-error-${question.question_id}`
        const error = answerErrors[question.question_id]
        return (
          <label key={question.question_id} className="agent-run__question">
            <span>{question.prompt}</span>
            {question.options.length > 0 ? (
              <select
                value={answers[question.question_id] ?? ''}
                disabled={isAnswering}
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? errorId : undefined}
                onChange={(event) => {
                  const { value } = event.target
                  setAnswers((current) => ({
                    ...current,
                    [question.question_id]: value,
                  }))
                }}
              >
                <option value="">请选择</option>
                {question.options.map((option) => (
                  <option key={option} value={option}>{option}</option>
                ))}
              </select>
            ) : (
              <textarea
                rows={2}
                value={answers[question.question_id] ?? ''}
                disabled={isAnswering}
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? errorId : undefined}
                onChange={(event) => {
                  const { value } = event.target
                  setAnswers((current) => ({
                    ...current,
                    [question.question_id]: value,
                  }))
                }}
              />
            )}
            {error && (
              <small id={errorId} className="agent-run__question-error">
                {error}
              </small>
            )}
          </label>
        )
      })}
      <button type="submit" disabled={isAnswering}>
        <SendHorizontal size={15} aria-hidden="true" />
        {isAnswering ? '提交中…' : '提交回答'}
      </button>
    </form>
  )
}

export type AgentRunTimelineProps = {
  run: AgentRun
  events: AgentTimelineEvent[]
  messages: AgentMessage[]
  pendingInput: AgentPendingInput | null
  action: AgentAction | null
  canDecideAction: boolean
  answerErrors: Record<string, string>
  isControlPending: boolean
  isAnswering: boolean
  isDeciding: boolean
  streamStatus: AgentStreamStatus
  onControl: (action: 'pause' | 'resume' | 'cancel') => void
  onAnswer: (answers: Record<string, string>) => void
  onDecision: (outcome: 'approve' | 'deny', reason?: string) => void
}

export function AgentRunTimeline({
  run,
  events,
  messages,
  pendingInput,
  action,
  canDecideAction,
  answerErrors,
  isControlPending,
  isAnswering,
  isDeciding,
  streamStatus,
  onControl,
  onAnswer,
  onDecision,
}: AgentRunTimelineProps) {
  const [decisionReason, setDecisionReason] = useState('')
  const progressEvent = [...events]
    .reverse()
    .find((event) => (
      event.event_type === 'run.progress' ||
      event.event_type === 'run.tool_called' ||
      event.event_type === 'run.tool_result'
    ) && typeof event.payload.summary === 'string')
  const progressSummary = progressEvent
    ? String(progressEvent.payload.summary)
    : null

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

      {progressSummary && !isAgentRunTerminal(run.status) && (
        <div className="agent-run__progress" role="status" aria-live="polite">
          <span className="agent-run__progress-dot" aria-hidden="true" />
          <span>{progressSummary}</span>
          {progressEvent?.event_type === 'run.tool_called' && (
            <span className="agent-run__progress-kind">工具调用</span>
          )}
        </div>
      )}

      {run.status === 'waiting_decision' && (
        action ? (
          <section
            className={`agent-run__action agent-run__action--${action.status}`}
            aria-label="Agent Action 决策"
          >
            <div className="agent-run__action-head">
              <div>
                <p className="agent-run__action-kicker">ACTION / DECISION</p>
                <h3>Agent 请求执行一个工具动作</h3>
              </div>
              <span className="agent-run__action-status">
                {actionStatusLabels[action.status] ?? action.status}
              </span>
            </div>
            <dl className="agent-run__action-meta">
              <div>
                <dt>工具</dt>
                <dd><code>{action.tool_name}@{action.tool_version}</code></dd>
              </div>
              <div>
                <dt>风险</dt>
                <dd>{actionRiskLabel(action.risk_level)}</dd>
              </div>
              <div>
                <dt>版本</dt>
                <dd><code>v{action.action_version}</code></dd>
              </div>
              <div>
                <dt>Action digest</dt>
                <dd><code>{action.action_digest}</code></dd>
              </div>
            </dl>
            <pre className="agent-run__action-summary">
              {JSON.stringify(action.summary, null, 2)}
            </pre>
            {action.status === 'waiting_decision' ? (
              <form
                className="agent-run__decision-form"
                onSubmit={(event) => {
                  event.preventDefault()
                  onDecision('approve', decisionReason)
                }}
              >
                <label>
                  <span>决策备注（可选）</span>
                  <textarea
                    rows={2}
                    value={decisionReason}
                    disabled={isDeciding}
                    maxLength={1000}
                    onChange={(event) => setDecisionReason(event.target.value)}
                  />
                </label>
                <div className="agent-run__decision-actions">
                  {!canDecideAction && (
                    <p className="agent-run__action-permission" role="status">
                      当前角色没有 data.manage，无法提交 Action 决策。
                    </p>
                  )}
                  <button
                    type="button"
                    className="agent-run__decision-button agent-run__decision-button--deny"
                    disabled={isDeciding || !canDecideAction}
                    onClick={() => onDecision('deny', decisionReason)}
                  >
                    <ShieldX size={15} aria-hidden="true" />
                    {isDeciding ? '提交中…' : '拒绝并停止动作'}
                  </button>
                  <button
                    type="submit"
                    className="agent-run__decision-button agent-run__decision-button--approve"
                    disabled={isDeciding || !canDecideAction}
                  >
                    <ShieldCheck size={15} aria-hidden="true" />
                    {isDeciding ? '提交中…' : '批准并继续'}
                  </button>
                </div>
              </form>
            ) : (
              <p className="agent-run__action-result" role="status">
                当前决策：{action.current_decision_outcome ?? action.status}
                {action.current_decision_source
                  ? `（${action.current_decision_source}）`
                  : ''}
              </p>
            )}
          </section>
        ) : (
          <p className="agent-run__notice" role="status">
            该运行正在等待人工决策，正在加载待决策 Action…
          </p>
        )
      )}

      {isAgentStreamDegraded(streamStatus) && (
        <p className="agent-run__notice agent-run__notice--warn" role="alert">
          {getAgentStreamStatusLabel(streamStatus)}。恢复连接前，页面上的状态可能不是最新的。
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

      {messages.length > 0 && (
        <ol className="agent-run__messages" aria-label="会话消息">
          {messages.map((message) => (
            <AgentMessageItem key={message.message_id} message={message} />
          ))}
        </ol>
      )}

      {pendingInput && (
        <AgentInputRequestForm
          key={`${pendingInput.pending_input_id}:${pendingInput.pending_input_version}`}
          pendingInput={pendingInput}
          answerErrors={answerErrors}
          isAnswering={isAnswering}
          onAnswer={onAnswer}
        />
      )}

      {run.status === 'waiting_input' && !pendingInput && (
        <p className="agent-run__notice" role="status">
          该运行正在等待补充信息，问题还没送达。稍候片刻，或刷新页面重新读取。
        </p>
      )}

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
              <time dateTime={event.occurred_at}>
                {formatEventTime(event.occurred_at)}
              </time>
            </li>
          )
        })}
      </ol>

      <p className="agent-run__footnote">
        时间线只呈现服务端真实下发的运行事件；Action 只展示服务端提供的脱敏摘要，不展示原始工具载荷。
      </p>
    </section>
  )
}
