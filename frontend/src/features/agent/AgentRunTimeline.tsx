import { ThemedSelect } from '../../components/forms/ThemedSelect'
import { useState } from 'react'
import { CirclePause, CirclePlay, CircleX, SendHorizontal } from 'lucide-react'
import { AgentActionDecisionCard } from './AgentActionDecisionCard'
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
              <ThemedSelect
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
              </ThemedSelect>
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
  answerErrors: Record<string, string>
  actionError: string | null
  isControlPending: boolean
  isAnswering: boolean
  isActionLoading: boolean
  isDecidingAction: boolean
  streamStatus: AgentStreamStatus
  onControl: (action: 'pause' | 'resume' | 'cancel') => void
  onAnswer: (answers: Record<string, string>) => void
  onDecideAction: (outcome: 'approve' | 'deny', reason?: string) => void
}

export function AgentRunTimeline({
  run,
  events,
  messages,
  pendingInput,
  action,
  answerErrors,
  actionError,
  isControlPending,
  isAnswering,
  isActionLoading,
  isDecidingAction,
  streamStatus,
  onControl,
  onAnswer,
  onDecideAction,
}: AgentRunTimelineProps) {
  return (
    <section className="agent-run" aria-label="Agent 运行">
      <header className="agent-run__head">
        <div>
          <p className="agent-run__purpose">{run.purpose}</p>
          <p className="agent-run__meta">
            <span>{formatBudgetUsage(run)}</span>
          </p>
        </div>
        <span
          className={`agent-run__status agent-run__status--${getAgentRunStatusClassName(run.status)}`}
        >
          {getAgentRunStatusLabel(run.status)}
        </span>
      </header>

      {(run.status === 'waiting_decision' || action) && (
        <AgentActionDecisionCard
          key={action
            ? `${action.action_id}:${action.action_version}`
            : `${run.pending_action_id ?? 'pending'}:${run.pending_action_version ?? 0}`}
          action={action}
          isLoading={isActionLoading}
          isDeciding={isDecidingAction}
          error={actionError}
          onDecide={onDecideAction}
        />
      )}

      {isAgentStreamDegraded(streamStatus) && (
        <p className="agent-run__notice agent-run__notice--warn" role="alert">
          {getAgentStreamStatusLabel(streamStatus)}。恢复连接前，页面上的状态可能不是最新的。
        </p>
      )}

      {isAgentRunTerminal(run.status) && run.terminal_reason && (
        <p className="agent-run__notice" role="status">
          结束原因：{run.terminal_reason}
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
                <strong>{getAgentEventLabel(event.event_type, event.payload)}</strong>
                {reason && <small>{reason}</small>}
              </div>
              <time dateTime={event.occurred_at}>
                {formatEventTime(event.occurred_at)}
              </time>
            </li>
          )
        })}
      </ol>

    </section>
  )
}
