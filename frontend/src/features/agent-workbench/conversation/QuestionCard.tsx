import { useMemo, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { ChevronLeft, ChevronRight, Minus, Maximize2 } from 'lucide-react'
import type { AgentPendingInput } from '../../agent/types'
import { Button } from '../ui/atoms'
import { cx } from '../ui/cx'
import { agentErrorText, useAgentWorkbenchLanguage } from '../i18n'
import './composer.css'

export type QuestionCardProps = {
  pending: AgentPendingInput
  /** 服务端逐题回执的校验错误（question_id → 文案）。 */
  errors: Record<string, string>
  isSubmitting: boolean
  onSubmit: (answers: Record<string, string>) => void
}

/**
 * 人工追问卡。
 *
 * 它**接管**输入卡的座位而不是叠在上面：同一时刻只该有一个东西等着你回应。
 *
 * 一次挂起可能带多道题，所以卡片自带翻页器（底部 `n/N` + 左右键），
 * 每道题各自记住答案，最后一次性提交——服务端要求答案集覆盖整个题面。
 *
 * 键盘：
 *   1–9      选中对应序号的选项（有选项的题）
 *   ←/→      翻页（焦点不在文本框里时）
 *   Enter    在自由文本框里是换行；提交要按底部的按钮或 Ctrl/Cmd+Enter
 *
 * 收起态只留标题行：问题仍然挂着，但视口还给上面的对话。
 *
 * 卡片的所有状态（答案、翻页位置、收起）都是**这一次挂起**的：调用方按
 * `pending_input_id + version` 给它 key，换一组题就是换一个组件实例，
 * 上一组的答案不会漏到新题面上。这比在 effect 里手动清空更可靠——
 * 少一处「忘了清哪个字段」的机会。
 */
export function QuestionCard({
  pending,
  errors,
  isSubmitting,
  onSubmit,
}: QuestionCardProps) {
  const { language, text } = useAgentWorkbenchLanguage()
  const questions = pending.questions
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [index, setIndex] = useState(0)
  const [minimized, setMinimized] = useState(false)
  const [localError, setLocalError] = useState<string | null>(null)

  const current = questions[Math.min(index, questions.length - 1)]
  const answered = useMemo(
    () => questions.filter((q) => (answers[q.question_id] ?? '').trim() !== '').length,
    [answers, questions],
  )
  const complete = answered === questions.length

  function setAnswer(questionId: string, value: string): void {
    setAnswers((currentAnswers) => ({ ...currentAnswers, [questionId]: value }))
    setLocalError(null)
  }

  function submit(): void {
    if (isSubmitting) return
    if (!complete) {
      // 指向第一道没答的题，而不是只给一句「请回答全部问题」。
      const missing = questions.findIndex(
        (q) => (answers[q.question_id] ?? '').trim() === '',
      )
      if (missing >= 0) setIndex(missing)
      setLocalError(text('请先回答所有问题再提交。', 'Answer every question before submitting.'))
      return
    }
    onSubmit(answers)
  }

  function onCardKeyDown(event: KeyboardEvent<HTMLDivElement>): void {
    const inField = event.target instanceof HTMLTextAreaElement
    if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
      event.preventDefault()
      submit()
      return
    }
    if (inField) return
    if (event.key === 'ArrowRight' && index < questions.length - 1) {
      event.preventDefault()
      setIndex(index + 1)
      return
    }
    if (event.key === 'ArrowLeft' && index > 0) {
      event.preventDefault()
      setIndex(index - 1)
      return
    }
    if (current === undefined || current.options.length === 0) return
    // 1–9 直选：这是这类卡片上最高频的动作，值得一个不用瞄准的入口。
    const digit = Number.parseInt(event.key, 10)
    if (Number.isInteger(digit) && digit >= 1 && digit <= current.options.length) {
      event.preventDefault()
      setAnswer(current.question_id, current.options[digit - 1] ?? '')
    }
  }

  if (current === undefined) return null

  const serverError = errors[current.question_id] ?? null
  const value = answers[current.question_id] ?? ''

  return (
    <div className="dsh-takeover">
      <div
        className={cx('dsh-takeover__card', minimized && 'is-minimized')}
        role="group"
        aria-label={text('Agent 追问', 'Agent follow-up')}
        onKeyDown={onCardKeyDown}
      >
        <div className="dsh-takeover__header">
          <div>
            <div className="dsh-takeover__eyebrow">{text('Agent 追问', 'Agent follow-up')}</div>
            <h2 className="dsh-takeover__title">
              {minimized
                ? language === 'en-US'
                  ? `${questions.length - answered} questions remaining`
                  : `还有 ${questions.length - answered} 个问题待回答`
                : current.prompt}
            </h2>
          </div>
          <div className="dsh-takeover__header-actions">
            <button
              type="button"
              className="dsh-takeover__icon-btn"
              aria-label={minimized ? text('展开追问', 'Expand follow-up') : text('收起追问', 'Minimize follow-up')}
              onClick={() => setMinimized((state) => !state)}
            >
              {minimized ? <Maximize2 size={14} /> : <Minus size={14} />}
            </button>
          </div>
        </div>

        {!minimized && (
          <div className="dsh-takeover__body">
            {current.options.length > 0 ? (
              <div className="dsh-question__options" role="radiogroup">
                {current.options.map((option, optionIndex) => (
                  <button
                    key={option}
                    type="button"
                    role="radio"
                    aria-checked={value === option}
                    className={cx(
                      'dsh-question__option',
                      value === option && 'is-selected',
                    )}
                    disabled={isSubmitting}
                    onClick={() => setAnswer(current.question_id, option)}
                  >
                    <span className="dsh-question__number" aria-hidden="true">
                      {optionIndex + 1}
                    </span>
                    <span className="dsh-question__copy">
                      <span className="dsh-question__label">{option}</span>
                    </span>
                  </button>
                ))}
                {/* 选项之外还给一行自由文本：服务端接受任意字符串，
                    把它藏起来只会逼用户在选项里挑一个不对的。 */}
                <div
                  className={cx(
                    'dsh-question__custom',
                    value !== '' &&
                      !current.options.includes(value) &&
                      'is-active',
                  )}
                >
                  <span className="dsh-question__number" aria-hidden="true">
                    ✎
                  </span>
                  <AnswerField
                    value={
                      current.options.includes(value) ? '' : value
                    }
                    placeholder={text('或者直接写下你的回答', 'Or write your own answer')}
                    disabled={isSubmitting}
                    onChange={(next) => setAnswer(current.question_id, next)}
                  />
                </div>
              </div>
            ) : (
              <div className="dsh-question__options">
                <div className="dsh-question__block">
                  <AnswerField
                    value={value}
                    placeholder={text('写下你的回答', 'Write your answer')}
                    disabled={isSubmitting}
                    autoFocus
                    onChange={(next) => setAnswer(current.question_id, next)}
                  />
                </div>
              </div>
            )}
          </div>
        )}

        <div className="dsh-takeover__footer">
          <div className="dsh-takeover__feedback" role="alert">
            {agentErrorText(serverError, language, 'This answer could not be accepted.') ?? localError ?? ''}
          </div>
          <div className="dsh-takeover__footer-actions">
            {questions.length > 1 && (
              <div className="dsh-takeover__pager">
                <button
                  type="button"
                  className="dsh-takeover__icon-btn"
                  aria-label={text('上一题', 'Previous question')}
                  disabled={index === 0}
                  onClick={() => setIndex(index - 1)}
                >
                  <ChevronLeft size={14} />
                </button>
                <span className="dsh-takeover__progress">
                  {index + 1} / {questions.length}
                </span>
                <button
                  type="button"
                  className="dsh-takeover__icon-btn"
                  aria-label={text('下一题', 'Next question')}
                  disabled={index === questions.length - 1}
                  onClick={() => setIndex(index + 1)}
                >
                  <ChevronRight size={14} />
                </button>
              </div>
            )}
            <Button
              variant="primary"
              size="sm"
              disabled={isSubmitting}
              onClick={submit}
            >
              {isSubmitting ? text('提交中…', 'Submitting…') : text('提交回答', 'Submit answers')}
            </Button>
          </div>
        </div>
      </div>
    </div>
  )
}

/**
 * 自增高的答案框：与输入卡同一套「镜像 + textarea」两层结构。
 * 镜像撑高度，textarea 拉满同一格；镜像在 6 行处封顶，之后由 textarea 内滚。
 */
function AnswerField({
  value,
  placeholder,
  disabled,
  autoFocus = false,
  onChange,
}: {
  value: string
  placeholder: string
  disabled: boolean
  autoFocus?: boolean
  onChange: (value: string) => void
}) {
  return (
    <div className="dsh-question__field">
      <div className="dsh-question__field-mirror" aria-hidden="true">
        {value === '' ? placeholder : `${value}\n`}
      </div>
      <textarea
        className="dsh-question__field-input"
        value={value}
        placeholder={placeholder}
        aria-label={placeholder}
        disabled={disabled}
        rows={1}
        autoFocus={autoFocus}
        onChange={(event) => onChange(event.target.value)}
      />
    </div>
  )
}
