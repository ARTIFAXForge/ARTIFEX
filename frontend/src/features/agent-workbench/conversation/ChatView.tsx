import { useMemo } from 'react'
import type {
  AgentMessage,
  AgentRun,
  AgentTimelineEvent,
} from '../../agent/types'
import { useElapsed } from '../ui/useElapsed'
import {
  buildTranscript,
  countCompletedPhases,
  deriveAgentPhaseRows,
  deriveAgentToolCalls,
  describeRunActivity,
  formatElapsed,
  isTerminalRunStatus,
  type AgentToolCall,
} from '../workbenchLogic'
import {
  AnswerTurn,
  AssistantTurn,
  QuestionTurn,
  StreamingTurn,
  SystemTurn,
  UserTurn,
} from './MessageItem'
import { ProcessBlock } from './ProcessBlock'
import { useAgentWorkbenchLanguage } from '../i18n'
import './conversation.css'

export type ChatViewProps = {
  run: AgentRun | null
  messages: AgentMessage[]
  events: AgentTimelineEvent[]
  error: string | null
  /** 正在流式生成的回答文本；null 表示当前没有在打字。 */
  streamingText?: string | null
  onDismissError: () => void
  onInspectCall?: (call: AgentToolCall) => void
}

/**
 * 转录。
 *
 * 这里**不是**滚动容器：滚的是 ConversationRoot 的 scrollBody，输入座位和转录
 * 因此在同一条滚动流里，滚轮划过输入卡也能带动整段对话。
 */
export function ChatView({
  run,
  messages,
  events,
  error,
  streamingText = null,
  onDismissError,
  onInspectCall,
}: ChatViewProps) {
  const { language, text } = useAgentWorkbenchLanguage()
  const calls = useMemo(() => deriveAgentToolCalls(events, language), [events, language])
  const live = run !== null && !isTerminalRunStatus(run.status)
  const items = useMemo(
    () => buildTranscript(messages, run?.run_id ?? null, events.length > 0),
    [events.length, messages, run?.run_id],
  )

  const questionMessages = useMemo(
    () => messages.filter((message) => message.message_type === 'input_request'),
    [messages],
  )

  // 「最新一条」按类型各算各的：用户与 Agent 的最后一条各自常驻动作行，
  // 更早的靠悬停显形。
  const latestUserId = lastIdOf(messages, 'user_message')
  const latestAssistantId = lastIdOf(messages, 'assistant_message')

  const phases = useMemo(
    () => deriveAgentPhaseRows(events, run?.status ?? null, language),
    [events, language, run?.status],
  )
  const elapsedMs = useElapsed(run?.created_at ?? null, live)
  const activity = describeRunActivity(events, run?.status ?? null, language)

  const processLabel = live
    ? language === 'en-US'
      ? `${activity} · ${countCompletedPhases(phases)}/${phases.length} phases complete`
      : `${activity} · 已完成 ${countCompletedPhases(phases)}/${phases.length} 阶段`
    : calls.length > 0
      ? language === 'en-US'
        ? `Execution · ${calls.length} tool calls`
        : `执行过程 · ${calls.length} 次工具调用`
      : text('执行过程', 'Execution')

  return (
    <div className="dsh-chat">
      <div className="dsh-chat__scroll">
        <div className="dsh-chat__column">
          {items.map((item, index) => {
            if (item.kind === 'process') {
              const nextIsAnswer = items[index + 1]?.kind === 'assistant'
              return (
                <div
                  key={item.key}
                  className="dsh-chat__flow-item"
                  data-process-answer={nextIsAnswer || undefined}
                >
                  <ProcessBlock
                    calls={calls}
                    label={processLabel}
                    defaultOpen={live}
                    onInspect={onInspectCall}
                  />
                </div>
              )
            }

            return (
              <div key={item.key} className="dsh-chat__flow-item">
                {item.kind === 'user' && (
                  <UserTurn
                    message={item.message}
                    latest={item.message.message_id === latestUserId}
                  />
                )}
                {item.kind === 'assistant' && (
                  <AssistantTurn
                    message={item.message}
                    latest={item.message.message_id === latestAssistantId}
                  />
                )}
                {item.kind === 'system' && <SystemTurn message={item.message} />}
                {item.kind === 'question' && (
                  <QuestionTurn message={item.message} />
                )}
                {item.kind === 'answer' && (
                  <AnswerTurn
                    message={item.message}
                    questionMessages={questionMessages}
                  />
                )}
              </div>
            )
          })}

          {/* 流式生成中的回答：真正的消息落库后由 AssistantTurn 取代它。 */}
          {streamingText !== null && (
            <div className="dsh-chat__flow-item">
              <StreamingTurn text={streamingText} />
            </div>
          )}

          {/* 回合状态行：运行中占一行的扫光文字，跑完就消失。 */}
          {live && (
            <div className="dsh-chat__flow-item">
              <span className="dsh-chat__turn-status" role="status">
                {activity}
                {elapsedMs !== null && (
                  <span className="dsh-chat__turn-clock">
                    {formatElapsed(elapsedMs)}
                  </span>
                )}
              </span>
            </div>
          )}

          {error !== null && (
            <div className="dsh-chat__flow-item">
              <div className="dsh-chat__error" role="alert">
                <span>{error}</span>
                <button type="button" onClick={onDismissError}>
                  {text('知道了', 'Dismiss')}
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function lastIdOf(
  messages: AgentMessage[],
  type: AgentMessage['message_type'],
): string | null {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const message = messages[index]
    if (message !== undefined && message.message_type === type) {
      return message.message_id
    }
  }
  return null
}
