import { useCallback, useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, MouseEvent, ReactNode } from 'react'
import { ArrowUp, Plus, Square, TriangleAlert } from 'lucide-react'
import { Toast } from '../ui/atoms'
import { Tooltip } from '../ui/Tooltip'
import { cx } from '../ui/cx'
import { useAgentWorkbenchLanguage } from '../i18n'
import { CommandMenu } from './CommandMenu'
import type { AgentCommandTemplate } from './commandTemplates'
import { composerInputId } from './composerFocus'
import './composer.css'

export type InputBarProps = {
  draft: string
  onDraftChange: (draft: string) => void
  onSubmit: () => void
  /** 停止当前运行；缺省表示这一刻没有可停止的运行。 */
  onStop?: () => void
  /** 顶部的一次性错误播报（提交失败、就绪探针失败等）。 */
  errorText?: string | null
  onErrorShown?: () => void
  placeholder: string
  /** 运行中：主键变成停止。 */
  running: boolean
  /** 机器忙（提交在途）：草稿只读，主键不可点。 */
  busy: boolean
  /** 整体不可用（无权限、运行时未就绪、正在恢复会话）。 */
  disabled: boolean
  variant?: 'hero' | 'docked'
  /** 控件行左侧的额外控件（监管模式胶囊等）。 */
  leftItems?: ReactNode
  /** 控件行右侧、发送键之前的额外控件。 */
  rightItems?: ReactNode
  /** 卡片上方的通知条。 */
  notice?: ReactNode
}

/** IME 关闭键的宽限窗：Safari 在 compositionend **之后**才派发那一次 keydown。 */
const compositionGraceMs = 10

/**
 * 输入卡。
 *
 * 文本面是一层「镜像 + textarea」的自增高结构：镜像撑高度，textarea 拉满同一个
 * 网格格子，外面的滚动口在 14 行处封顶并接管滚动。上游用的是 Lexical 编辑器
 * （为了 @ 引用的装饰节点），本仓库装不了新依赖，所以退回原生 textarea——
 * 换掉的只有富文本装饰，几何、上限与滚动行为保持一致。
 *
 * 键盘契约（照抄上游 keymap）：
 *
 *   Shift+Enter    **无条件**换行，在 IME 守卫之前判定
 *   Enter          提交；正在输入法组词时既不提交也不换行，交给 IME
 *   长按 Enter     只发一次：repeat 的那些不重复提交
 *
 * IME 守卫要三个信号一起看：`isComposing`（多数引擎）、`keyCode === 229`
 * （老引擎在没有 isComposing 时发的组词信号）、以及 compositionend 之后
 * 10ms 的宽限窗（Safari 的迟到 keydown）。少一个，中文用户按回车选词就会
 * 把半句话直接发出去。
 */
export function InputBar({
  draft,
  onDraftChange,
  onSubmit,
  onStop,
  errorText = null,
  onErrorShown,
  placeholder,
  running,
  busy,
  disabled,
  variant = 'docked',
  leftItems,
  rightItems,
  notice,
}: InputBarProps) {
  const { text } = useAgentWorkbenchLanguage()
  const field = useRef<HTMLTextAreaElement | null>(null)
  const scroll = useRef<HTMLDivElement | null>(null)
  const composing = useRef(false)
  const composingUntil = useRef(0)

  const [toast, setToast] = useState<{ seq: number; text: string } | null>(null)
  const [commandsOpen, setCommandsOpen] = useState(false)
  const toastSeq = useRef(0)

  // seq 给 Toast 当 key：同一句错误再次发生时换 key 才会重新走
  // 「停留 → 淡出」，而不是复用一个已经淡完的节点。
  useEffect(() => {
    if (errorText === null || errorText === '') return
    toastSeq.current += 1
    setToast({ seq: toastSeq.current, text: errorText })
    onErrorShown?.()
  }, [errorText, onErrorShown])

  const empty = draft.trim() === ''
  /*
   * 运行中主键一律是「停」，键盘的 Enter 也一并让位。
   *
   * 上游在运行中允许继续发（那一句进队列，或者去「转向」正在跑的回合）；这套
   * 后端没有队列语义，一个会话同时只接受一个 Run。所以与其让按钮亮着、点下去
   * 收一句「当前任务还在运行」，不如把这一刻的唯一可用动作明摆出来。草稿留在
   * 框里，停下之后原样可发。
   */
  const primaryStops = running
  const canSend = !empty && !disabled && !busy && !running
  const editable = !disabled && !busy

  // 自增高：镜像层拿到与 textarea 完全一致的文本，末尾补一个换行——
  // 否则以换行结尾的草稿会少算一行。
  const mirrorText = draft === '' ? placeholder : `${draft}\n`

  // 光标进入可视区。浏览器自己会为「打字」做这件事，这里补的是它不动作的
  // 路径：程序化聚焦、以及切换会话后恢复的长草稿停在头部。
  const revealCaret = useCallback(() => {
    const element = field.current
    const box = scroll.current
    if (element === null || box === null) return
    if (box.scrollHeight <= box.clientHeight) return
    // textarea 拿不到可查询的光标矩形，用「光标在末尾」近似：这正好覆盖
    // 连续输入与恢复长草稿两种情况。
    if (element.selectionStart === element.value.length) {
      box.scrollTop = box.scrollHeight
    }
  }, [])

  useEffect(() => {
    if (draft === '') return
    revealCaret()
  }, [draft, revealCaret])

  // 滚轮接力：草稿这个封顶的盒子在当前方向上还能动，就保留原生滚动；
  // 只有到它自己的边界才把增量转给对话滚动口。短草稿因此不会「吃掉」手势，
  // 长草稿也仍然能在框内滚。
  useEffect(() => {
    const element = scroll.current
    if (element === null) return
    const onWheel = (event: WheelEvent): void => {
      const host = element.closest('[data-conversation-scroll]')
      if (!(host instanceof HTMLElement) || event.deltaY === 0) return
      const atTop = element.scrollTop <= 0
      const atEnd =
        element.scrollTop + element.clientHeight >= element.scrollHeight - 1
      if ((event.deltaY < 0 && !atTop) || (event.deltaY > 0 && !atEnd)) return
      event.preventDefault()
      host.scrollTop += event.deltaY
    }
    element.addEventListener('wheel', onWheel, { passive: false })
    return () => element.removeEventListener('wheel', onWheel)
  }, [])

  function recentlyComposing(): boolean {
    return composing.current || Date.now() < composingUntil.current
  }

  function isComposingEvent(event: KeyboardEvent<HTMLTextAreaElement>): boolean {
    return (
      event.nativeEvent.isComposing ||
      // keyCode 229 是老引擎在没有 isComposing 时发出的组词信号。
      event.nativeEvent.keyCode === 229 ||
      recentlyComposing()
    )
  }

  function onCompositionStart(): void {
    composing.current = true
  }

  function onCompositionEnd(): void {
    composing.current = false
    composingUntil.current = Date.now() + compositionGraceMs
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>): void {
    if (event.key !== 'Enter') return
    // Shift+Enter 无条件换行——放在 IME 守卫之前判定，这样「用换行关掉组词」
    // 这个手势仍然只是换行。
    if (event.shiftKey) return
    if (isComposingEvent(event)) {
      // 这一次 Enter 属于输入法（选词）：既不提交也不换行，也不 preventDefault
      // ——手势的所有权在浏览器那边。
      return
    }
    event.preventDefault()
    if (event.repeat) return // 按住回车不该连发
    if (!canSend) return
    onSubmit()
  }

  // 按钮按下会从文本框抢走焦点，在 mousedown 阶段压掉它，打字就是连续的。
  function keepFocus(event: MouseEvent<HTMLButtonElement>): void {
    event.preventDefault()
    field.current?.focus({ preventScroll: true })
  }

  function applyCommand(command: AgentCommandTemplate): void {
    const nextDraft = draft.trim() === ''
      ? command.prompt
      : `${command.prompt}\n\n${draft}`
    onDraftChange(nextDraft)
    setCommandsOpen(false)
    window.requestAnimationFrame(() => {
      const element = field.current
      if (element === null) return
      element.focus({ preventScroll: true })
      element.setSelectionRange(nextDraft.length, nextDraft.length)
      revealCaret()
    })
  }

  const primaryLabel = primaryStops
    ? text('停止运行', 'Stop run')
    : text('发送', 'Send')

  return (
    <div className={cx('dsh-input', variant === 'hero' && 'dsh-input--hero')}>
      {toast !== null && (
        <Toast
          key={toast.seq}
          text={toast.text}
          icon={<TriangleAlert size={16} />}
          onDone={() => setToast(null)}
        />
      )}
      {notice}
      <div className="dsh-input__card" data-composer-card>
        <div ref={scroll} className="dsh-input__scroll" data-input-scroll>
          <div className="dsh-input__grow">
            <div className="dsh-input__stack">
              {/* 高度标尺，永不绘制。两层共享字号、行高、内衬与换行规则。 */}
              <div className="dsh-input__mirror" aria-hidden="true">
                {mirrorText}
              </div>
              <textarea
                ref={field}
                id={composerInputId}
                className="dsh-input__field"
                value={draft}
                placeholder={placeholder}
                /* 稳定的可访问名。占位符跟着状态换措辞（未就绪、运行中、常态），
                   拿它当名字会让读屏软件每次状态变化都重新播报一个「新控件」。 */
                aria-label={text('指令输入', 'Prompt input')}
                disabled={disabled}
                readOnly={busy}
                rows={1}
                onChange={(event) => onDraftChange(event.target.value)}
                onKeyDown={onKeyDown}
                onCompositionStart={onCompositionStart}
                onCompositionEnd={onCompositionEnd}
              />
            </div>
          </div>
        </div>

        <div className="dsh-input__row">
          <div className="dsh-input__tools">
            <div className="dsh-command-anchor">
              <Tooltip label={text('常用指令', 'Prompt shortcuts')} side="top" delayMs={500}>
                <button
                  type="button"
                  className="dsh-input__add"
                  aria-label={text('常用指令', 'Prompt shortcuts')}
                  aria-haspopup="dialog"
                  aria-expanded={commandsOpen}
                  disabled={!editable}
                  onMouseDown={keepFocus}
                  onClick={() => setCommandsOpen((current) => !current)}
                >
                  <Plus size={14} strokeWidth={2} />
                </button>
              </Tooltip>
              <CommandMenu
                open={commandsOpen}
                onClose={() => setCommandsOpen(false)}
                onSelect={applyCommand}
              />
            </div>
            <div className="dsh-input__modes">{leftItems}</div>
          </div>

          <div className="dsh-input__trailing">
            {busy && <span className="dsh-input__pending" aria-hidden="true" />}
            {rightItems}
            <Tooltip label={primaryLabel} side="top" delayMs={500}>
              <button
                type="button"
                className={cx(
                  'dsh-input__primary',
                  primaryStops && 'dsh-input__primary--stop',
                )}
                aria-label={primaryLabel}
                disabled={primaryStops ? onStop === undefined : !canSend}
                onMouseDown={keepFocus}
                onClick={primaryStops ? onStop : onSubmit}
              >
                {primaryStops ? (
                  <Square size={13} strokeWidth={0} fill="currentColor" />
                ) : (
                  <ArrowUp size={17} strokeWidth={2.4} />
                )}
              </button>
            </Tooltip>
          </div>
        </div>
      </div>
    </div>
  )
}
