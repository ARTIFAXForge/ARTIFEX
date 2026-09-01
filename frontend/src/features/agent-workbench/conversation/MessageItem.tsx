import { useCallback, useState } from 'react'
import { Check, Copy } from 'lucide-react'
import type { AgentMessage } from '../../agent/types'
import {
  getAgentAnswers,
  getAgentInputQuestions,
  getAgentMessageText,
} from '../../agent/agentLogic'
import { formatClockTime } from '../workbenchLogic'
import { renderMarkdown } from './markdown'
import { useAgentWorkbenchLanguage } from '../i18n'
import './conversation.css'

/**
 * 复制按钮的反馈：图标切成对勾，1.2s 后自己变回来。
 * 不弹 toast——这个动作的结果就在指尖，播报是多余的噪音。
 */
function useCopyFeedback(): [boolean, (text: string) => void] {
  const [copied, setCopied] = useState(false)
  const copy = useCallback((text: string) => {
    void navigator.clipboard
      ?.writeText(text)
      .then(() => {
        setCopied(true)
        window.setTimeout(() => setCopied(false), 1200)
      })
      .catch(() => {
        // 剪贴板被浏览器策略拒绝时保持静默：复制失败不值得打断阅读。
      })
  }, [])
  return [copied, copy]
}

/**
 * 用户那一轮：右对齐气泡，下面一行是时间与复制。
 * 动作行只有最新一条常驻，更早的靠悬停/聚焦显形（用透明度，布局高度不变）。
 */
export function UserTurn({
  message,
  latest,
}: {
  message: AgentMessage
  latest: boolean
}) {
  const { language, text } = useAgentWorkbenchLanguage()
  const messageText = getAgentMessageText(message)
  const [copied, copy] = useCopyFeedback()
  if (!messageText) return null

  return (
    <div
      className="dsh-msg-user"
      data-actions-reveal={latest ? 'always' : 'hover'}
    >
      <div className="dsh-msg-user__stack">
        <div className="dsh-bubble">{messageText}</div>
      </div>
      <div className="dsh-msg-actions">
        <span className="dsh-msg-actions__time">
          {formatClockTime(message.created_at, language)}
        </span>
        <button
          type="button"
          className="dsh-msg-actions__btn"
          aria-label={copied ? text('已复制', 'Copied') : text('复制这条消息', 'Copy message')}
          onClick={() => copy(messageText)}
        >
          {copied ? <Check size={15} /> : <Copy size={15} />}
        </button>
      </div>
    </div>
  )
}

/** Agent 那一轮的正文。没有气泡：长回答加了底色反而更难读。 */
export function AssistantTurn({
  message,
  latest,
}: {
  message: AgentMessage
  latest: boolean
}) {
  const { language, text } = useAgentWorkbenchLanguage()
  const messageText = getAgentMessageText(message)
  const [copied, copy] = useCopyFeedback()
  if (!messageText) return null

  return (
    <div data-actions-reveal={latest ? 'always' : 'hover'}>
      <div className="dsh-answer">{renderMarkdown(messageText)}</div>
      <div className="dsh-msg-actions">
        <button
          type="button"
          className="dsh-msg-actions__btn"
          aria-label={copied ? text('已复制', 'Copied') : text('复制这条回答', 'Copy response')}
          onClick={() => copy(messageText)}
        >
          {copied ? <Check size={15} /> : <Copy size={15} />}
        </button>
        <span className="dsh-msg-actions__time">
          {formatClockTime(message.created_at, language)}
        </span>
      </div>
    </div>
  )
}

/**
 * Agent 正在生成的这一轮：与 AssistantTurn 同一套正文版式，但只读、不落
 * 动作行——这条文本还不是持久消息，完成时会被真正的 AssistantTurn 替换。
 * 呼吸光标挂在最后一个段落上，由 CSS 动画驱动。
 */
export function StreamingTurn({ text }: { text: string }) {
  if (!text) return null
  return (
    <div aria-live="polite">
      <div className="dsh-answer dsh-answer--streaming">
        {renderMarkdown(text)}
      </div>
    </div>
  )
}

/** 系统消息：一行提示语气的次级文本，不进气泡也不给动作。 */
export function SystemTurn({ message }: { message: AgentMessage }) {
  const text = getAgentMessageText(message)
  if (!text) return null
  return <div className="dsh-chat__hint">{text}</div>
}

/**
 * 历史里的一次追问。这是**已经发生过**的问答记录，不是待办：
 * 待回答的那一次由输入座位上的接管卡承担，所以这里只读、不带控件。
 */
export function QuestionTurn({ message }: { message: AgentMessage }) {
  const { text } = useAgentWorkbenchLanguage()
  const questions = getAgentInputQuestions(message)
  if (questions.length === 0) return null
  return (
    <div className="dsh-tool__card" style={{ marginLeft: 0 }}>
      <div className="dsh-tool__section">
        <span className="dsh-tool__label">{text('追问', 'Follow-up')}</span>
        <span className="dsh-tool__value">
          {questions.map((question) => question.prompt).join('\n')}
        </span>
      </div>
    </div>
  )
}

/** 历史里的一次人工回答。 */
export function AnswerTurn({
  message,
  questionMessages,
}: {
  message: AgentMessage
  /** 同一会话里的追问消息，用来把答案配回它的问题文本。 */
  questionMessages: AgentMessage[]
}) {
  const { language } = useAgentWorkbenchLanguage()
  const answers = getAgentAnswers(message)
  const entries = Object.entries(answers)
  if (entries.length === 0) return null

  // 用 pending_input_id 把答案接回提问那一条；接不上就只显示答案本身，
  // 不去猜——猜错会把答案挂到别的问题下面。
  const source = questionMessages.find(
    (candidate) =>
      candidate.pending_input_id !== null &&
      candidate.pending_input_id === message.pending_input_id,
  )
  const prompts = new Map(
    (source ? getAgentInputQuestions(source) : []).map((question) => [
      question.question_id,
      question.prompt,
    ]),
  )

  return (
    <div className="dsh-msg-user">
      <div className="dsh-msg-user__stack">
        <div className="dsh-bubble">
          {entries.map(([questionId, answer]) => (
            <div key={questionId}>
              {prompts.has(questionId) && (
                <div
                  style={{
                    color: 'var(--dsw-alias-label-tertiary)',
                    fontSize: 'var(--dsh-content-font-size-secondary, 13px)',
                  }}
                >
                  {prompts.get(questionId)}
                </div>
              )}
              {answer}
            </div>
          ))}
        </div>
      </div>
      <div className="dsh-msg-actions">
        <span className="dsh-msg-actions__time">
          {formatClockTime(message.created_at, language)}
        </span>
      </div>
    </div>
  )
}
