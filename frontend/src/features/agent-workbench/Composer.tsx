import { useEffect, useRef } from 'react'

export type ComposerProps = {
  draft: string
  canRunAgent: boolean
  isSubmitting: boolean
  /** 这一轮已经跑起来了；后端一个会话同时只接一个 Run。 */
  isLocked: boolean
  /** 运行仍在进行：主按钮变成停止，和网页版对话一致。 */
  isLive: boolean
  /** 运行已经结束：主按钮变成「开始新对话」。 */
  isFinished: boolean
  isControlPending: boolean
  /**
   * 服务端此刻为什么不接新 Run，取自它自己的就绪证明。非空时禁用输入区，
   * 而不是让用户打完字再吃一个 503。
   */
  runtimeBlockedReason: string | null
  onDraftChange: (value: string) => void
  onSubmit: () => void
  onStop: () => void
  onNewChat: () => void
}

export function Composer({
  draft,
  canRunAgent,
  isSubmitting,
  isLocked,
  isLive,
  isFinished,
  isControlPending,
  runtimeBlockedReason,
  onDraftChange,
  onSubmit,
  onStop,
  onNewChat,
}: ComposerProps) {
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const disabled =
    !canRunAgent || isLocked || isSubmitting || runtimeBlockedReason !== null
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
    if (isLive) return 'Agent 正在执行这条指令…'
    if (isFinished) return '这次任务已经结束。开始新对话可以下达下一条指令。'
    if (isLocked) return '当前任务已在运行；新建对话后可以下达新的指令。'
    return '描述你要交给 Agent 的任务，例如「梳理近 30 天人工智能领域的新兴岗位」…'
  }

  return (
    <div className="aw-composer">
      <div className="aw-composer__box">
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
            if (event.key !== 'Enter' || event.shiftKey) return
            event.preventDefault()
            if (canSend) onSubmit()
          }}
        />
        {isLive ? (
          <button
            className="aw-send aw-send--stop"
            type="button"
            aria-label="停止本次运行"
            title="停止本次运行"
            disabled={isControlPending}
            onClick={onStop}
          >
            <span className="aw-send__square" aria-hidden="true" />
          </button>
        ) : isFinished ? (
          <button
            className="aw-send aw-send--new"
            type="button"
            aria-label="开始新对话"
            title="开始新对话"
            onClick={onNewChat}
          >
            ＋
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
            {isSubmitting ? '…' : '↑'}
          </button>
        )}
      </div>
      <p className="aw-composer__foot">
        {runtimeBlockedReason ?? '逐步确认 · 高风险操作需人工审批 · 回车发送，Shift + 回车换行'}
      </p>
    </div>
  )
}
