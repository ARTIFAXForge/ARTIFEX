import { useEffect, useRef } from 'react'
import {
  ArrowUp,
  FolderOpen,
  Paperclip,
  ShieldCheck,
  Sparkles,
  Square,
} from 'lucide-react'
import type {
  AgentModelOption,
  AgentReasoningEffort,
} from '../agent/types'

export type ComposerProps = {
  draft: string
  canRunAgent: boolean
  isSubmitting: boolean
  /** 这一轮已经跑起来了；后端一个会话同时只接一个 Run。 */
  isLocked: boolean
  /** 运行仍在进行：主按钮变成停止，和网页版对话一致。 */
  isLive: boolean
  /** 运行已经结束：Composer 重新开放，在同一个 Session 创建下一轮。 */
  isFinished: boolean
  isControlPending: boolean
  model: string | null
  reasoningEffort: AgentReasoningEffort | null
  availableModels: AgentModelOption[]
  isConfigurationLoading: boolean
  isConfigurationSaving: boolean
  configurationError: string | null
  /**
   * 服务端此刻为什么不接新 Run，取自它自己的就绪证明。非空时禁用输入区，
   * 而不是让用户打完字再吃一个 503。
   */
  runtimeBlockedReason: string | null
  onDraftChange: (value: string) => void
  onSubmit: () => void
  onStop: () => void
  onModelChange: (model: string) => void
}

export function Composer({
  draft,
  canRunAgent,
  isSubmitting,
  isLocked,
  isLive,
  isFinished,
  isControlPending,
  model,
  reasoningEffort,
  availableModels,
  isConfigurationLoading,
  isConfigurationSaving,
  configurationError,
  runtimeBlockedReason,
  onDraftChange,
  onSubmit,
  onStop,
  onModelChange,
}: ComposerProps) {
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const disabled =
    !canRunAgent
    || isLocked
    || isSubmitting
    || isConfigurationLoading
    || isConfigurationSaving
    || runtimeBlockedReason !== null
  const canSend = !disabled && draft.trim().length > 0

  /*
   * 输入框跟着内容长高，到上限再滚动——固定行高的多行输入在写长指令时只能盲写。
   * 高度必须先归零再读 scrollHeight，否则删字时收不回去。
   *
   * 空输入直接交回 CSS 的 min-height，不去量：空 textarea 的 scrollHeight 把
   * placeholder 的折行也算进去，量出来的是那句提示文案有多高，不是内容有多高
   * ——首屏因此会开出一个半屏高的输入框。
   */
  useEffect(() => {
    const node = inputRef.current
    if (!node) return
    if (!draft) {
      node.style.height = ''
      return
    }
    node.style.height = 'auto'
    node.style.height = `${Math.min(node.scrollHeight, 220)}px`
  }, [draft])

  function placeholder(): string {
    if (runtimeBlockedReason) return runtimeBlockedReason
    if (!canRunAgent) return '当前角色没有 Agent 运行权限。'
    if (isConfigurationLoading) return '正在读取 Agent 模型与会话配置…'
    if (isConfigurationSaving) return '正在保存会话配置…'
    if (isLive) return 'Agent 正在执行这条指令…'
    if (isFinished) return '继续追问或交代下一步；上下文会保留在当前会话中。'
    if (isLocked) return '当前任务已在运行；结束后可在这条会话中继续下达指令。'
    return '描述你要交给 Agent 的任务，例如「梳理近 30 天人工智能领域的新兴岗位」…'
  }

  return (
    <div className="aw-composer">
      <div className="aw-composer__context" aria-label="会话配置">
        <span>
          <FolderOpen aria-hidden="true" />
          当前工作区
        </span>
        <label className="aw-composer__model">
          <Sparkles aria-hidden="true" />
          <span className="sr-only">模型</span>
          <select
            aria-label="模型"
            value={model ?? ''}
            disabled={
              !canRunAgent
              || isLocked
              || isConfigurationLoading
              || isConfigurationSaving
              || availableModels.length === 0
            }
            title={configurationError ?? '切换当前会话后续运行使用的模型'}
            onChange={(event) => onModelChange(event.target.value)}
          >
            {model === null && <option value="">读取模型…</option>}
            {model !== null && !availableModels.some((option) => option.id === model) && (
              <option value={model}>{model.split('/').at(-1) ?? model}</option>
            )}
            {availableModels.map((option) => (
              <option key={option.id} value={option.id}>{option.label}</option>
            ))}
          </select>
          {reasoningEffort && <small>· {reasoningEffort}</small>}
        </label>
      </div>
      <div className="aw-composer__box" data-composer-card>
        <textarea
          id="aw-composer-input"
          ref={inputRef}
          className="aw-composer__input"
          rows={1}
          value={draft}
          disabled={disabled}
          aria-label="指令输入"
          placeholder={placeholder()}
          onChange={(event) => onDraftChange(event.target.value)}
          onKeyDown={(event) => {
            // Enter confirms the active candidate in CJK input methods. It is
            // not a send gesture until composition has actually finished.
            if (event.nativeEvent.isComposing || event.keyCode === 229) return
            if (event.key !== 'Enter' || event.shiftKey) return
            event.preventDefault()
            if (canSend) onSubmit()
          }}
        />
        <div className="aw-composer__actions">
          <button
            className="aw-composer__attach"
            type="button"
            aria-label="添加上下文（暂未开放）"
            title="附件与上下文选择即将开放"
            disabled
          >
            <Paperclip aria-hidden="true" />
          </button>
          <span className="aw-composer__permission">
            <ShieldCheck aria-hidden="true" />
            逐步确认
          </span>
          <span className="aw-composer__action-spacer" />
          {isLive ? (
            <button
              className="aw-send aw-send--stop"
              type="button"
              aria-label="停止本次运行"
              title="停止本次运行"
              disabled={isControlPending}
              onClick={onStop}
            >
              <Square aria-hidden="true" />
            </button>
          ) : (
            <button
              className="aw-send"
              type="button"
              aria-label="发送"
              title="发送（回车）"
              disabled={!canSend}
              onClick={onSubmit}
            >
              {isSubmitting ? '…' : <ArrowUp aria-hidden="true" />}
            </button>
          )}
        </div>
      </div>
      <p className="aw-composer__foot">
        {configurationError
          ?? runtimeBlockedReason
          ?? (isFinished
            ? '继续发送会复用当前会话上下文 · 高风险操作仍需人工审批'
            : '高风险操作需人工审批 · 回车发送，Shift + 回车换行')}
      </p>
    </div>
  )
}
