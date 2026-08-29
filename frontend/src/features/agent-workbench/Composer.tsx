import { useRef } from 'react'
import { agentIntents, type AgentIntent } from './intents'

export type ComposerProps = {
  intent: AgentIntent
  draft: string
  canRunAgent: boolean
  isSubmitting: boolean
  /** A run already owns this session; a new intent needs a new task. */
  isLocked: boolean
  /**
   * Why the server currently refuses new Runs, from its own readiness proof.
   * Non-null disables the composer instead of letting the submit earn a 503.
   */
  runtimeBlockedReason: string | null
  executionModeNote: string
  onIntentChange: (intent: AgentIntent) => void
  onDraftChange: (value: string) => void
  onSubmit: () => void
}

export function Composer({
  intent,
  draft,
  canRunAgent,
  isSubmitting,
  isLocked,
  runtimeBlockedReason,
  executionModeNote,
  onIntentChange,
  onDraftChange,
  onSubmit,
}: ComposerProps) {
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const disabled =
    !canRunAgent || isLocked || isSubmitting || runtimeBlockedReason !== null
  const canSend = !disabled && draft.trim().length > 0

  return (
    <div className="aw-composer">
      <div className="aw-intents" role="group" aria-label="意图模式">
        {agentIntents.map((option) => (
          <button
            key={option.id}
            type="button"
            className={`aw-intent${option.id === intent.id ? ' is-selected' : ''}`}
            aria-pressed={option.id === intent.id}
            disabled={disabled}
            title={
              runtimeBlockedReason
                ? runtimeBlockedReason
                : isLocked
                  ? '当前任务已在运行，新建任务后可切换意图'
                  : option.purpose
            }
            onClick={() => {
              onIntentChange(option)
              inputRef.current?.focus()
            }}
          >
            {option.label}
          </button>
        ))}
      </div>

      <div className="aw-composer__box">
        <textarea
          id="aw-composer-input"
          ref={inputRef}
          className="aw-composer__input"
          value={draft}
          disabled={disabled}
          aria-label="指令输入"
          placeholder={
            runtimeBlockedReason
              ? runtimeBlockedReason
              : isLocked
                ? '当前任务已在运行；新建任务后可下达新的指令。'
                : canRunAgent
                  ? intent.placeholder
                  : '当前角色没有 Agent 运行权限。'
          }
          onChange={(event) => onDraftChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== 'Enter' || event.shiftKey) return
            event.preventDefault()
            if (canSend) onSubmit()
          }}
        />
        <div className="aw-composer__foot">
          <span className="aw-composer__hint">
            {runtimeBlockedReason ?? executionModeNote}
          </span>
          <div className="aw-decisionbar__spacer" />
          <span className="aw-composer__hint" aria-hidden="true">
            ⏎ 发送
          </span>
          <button
            className="aw-btn aw-btn--primary aw-btn--small"
            type="button"
            disabled={!canSend}
            onClick={onSubmit}
          >
            {isSubmitting ? '提交中…' : '发送'}
          </button>
        </div>
      </div>
    </div>
  )
}
