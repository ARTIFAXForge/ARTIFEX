import { useState } from 'react'
import { ChevronDown, ChevronRight, Wrench } from 'lucide-react'
import { StateDot } from '../ui/atoms'
import { cx } from '../ui/cx'
import { useAgentWorkbenchLanguage } from '../i18n'
import {
  formatToolDuration,
  getAgentToolCallStatusLabel,
  getAgentToolLabel,
  type AgentToolCall,
} from '../workbenchLogic'
import './conversation.css'

/**
 * 一次工具调用。
 *
 * 收起时是 24px 的一行：[图标] 工具名 · [圆点] 摘要 …… 耗时。
 * 摘要用的是服务端自己写的那一句；展开后是事件流真正带回来的字段。
 *
 * **原始入参与工具输出按设计不出库**（事件流是安全投影），所以展开态明说这一点
 * 并给出可校验的 SHA-256 摘要与结果字段名，而不是让读者以为数据丢了。
 */
function ToolRow({
  call,
  onInspect,
}: {
  call: AgentToolCall
  onInspect?: (call: AgentToolCall) => void
}) {
  const { language, text } = useAgentWorkbenchLanguage()
  const [open, setOpen] = useState(false)
  const running = call.status === null || call.status === 'started'
  const failed =
    call.status === 'failed' ||
    call.status === 'denied' ||
    call.status === 'invalid'
  const waiting =
    call.status === 'waiting_human' || call.status === 'waiting_ai'
  const duration = formatToolDuration(call.durationMs)

  return (
    <div
      className="dsh-tool"
      data-state={running ? 'running' : failed ? 'failed' : 'done'}
      data-tool={call.toolName}
    >
      <button
        type="button"
        className="dsh-tool__row"
        aria-expanded={open}
        onClick={() => setOpen((state) => !state)}
      >
        {/* 静息态图标说「这是什么」，悬停换成箭头说「点它会怎样」。 */}
        <span className="dsh-tool__leading" aria-hidden="true">
          <span className="dsh-tool__icon-idle">
            <Wrench size={13} strokeWidth={1.8} />
          </span>
          <span className="dsh-tool__icon-hover">
            {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          </span>
        </span>
        <span className="dsh-tool__title">
          {getAgentToolLabel(call.toolName, language)}
        </span>
        <span className="dsh-tool__sep" aria-hidden="true" />
        {running ? (
          <StateDot state="ongoing" size={10} />
        ) : (
          <StateDot
            state={failed ? 'error' : waiting ? 'warning' : 'done'}
            size={8}
          />
        )}
        <span
          className={cx('dsh-tool__summary', failed && 'dsh-tool__summary--error')}
          style={{ marginLeft: 8 }}
          title={call.summary ?? undefined}
        >
          {call.summary ?? getAgentToolCallStatusLabel(call.status, language)}
        </span>
        {duration !== null && (
          <span className="dsh-tool__trailing">{duration}</span>
        )}
        <span className="dsh-sr-only">
          {getAgentToolCallStatusLabel(call.status, language)}
        </span>
      </button>

      {open && (
        <div>
          <div className="dsh-tool__card">
            <div className="dsh-tool__section">
              <span className="dsh-tool__label">{text('工具', 'Tool')}</span>
              <span className="dsh-tool__value">
                {call.toolName}
                {call.toolVersion ? `@${call.toolVersion}` : ''}
              </span>
              <span className="dsh-tool__label">{text('状态', 'Status')}</span>
              <span className="dsh-tool__value" data-error={failed || undefined}>
                {getAgentToolCallStatusLabel(call.status, language)}
                {call.errorCode ? ` · ${call.errorCode}` : ''}
              </span>
              {call.riskLevel !== null && (
                <>
                  <span className="dsh-tool__label">{text('风险层级', 'Risk level')}</span>
                  <span className="dsh-tool__value">R{call.riskLevel}</span>
                </>
              )}
              {duration !== null && (
                <>
                  <span className="dsh-tool__label">{text('耗时', 'Duration')}</span>
                  <span className="dsh-tool__value">{duration}</span>
                </>
              )}
              {call.resultKeys.length > 0 && (
                <>
                  <span className="dsh-tool__label">{text('结果字段', 'Result fields')}</span>
                  <span className="dsh-tool__value">
                    {call.resultKeys.join(' · ')}
                  </span>
                </>
              )}
            </div>
            <div className="dsh-tool__divider" aria-hidden="true" />
            <div className="dsh-tool__section">
              <span className="dsh-tool__label">{text('调用 ID', 'Call ID')}</span>
              <span className="dsh-tool__value">{call.callId}</span>
              {call.inputDigest !== null && (
                <>
                  <span className="dsh-tool__label">{text('入参摘要', 'Input digest')}</span>
                  <span className="dsh-tool__value">{call.inputDigest}</span>
                </>
              )}
              {call.outputDigest !== null && (
                <>
                  <span className="dsh-tool__label">{text('结果摘要', 'Output digest')}</span>
                  <span className="dsh-tool__value">{call.outputDigest}</span>
                </>
              )}
            </div>
            <p className="dsh-tool__note">
              {text(
                '事件流按安全投影下发：原始入参与结果正文不出库，这里给出的是可校验的 SHA-256 摘要与结果字段名。',
                'The event stream contains a safe projection. Raw inputs and result bodies never leave the service; this view shows verifiable SHA-256 digests and result field names.',
              )}
            </p>
          </div>
          {onInspect !== undefined && (
            <button
              type="button"
              className="dsh-tool__inspect"
              onClick={() => onInspect(call)}
            >
              {text('在运行轨迹中查看', 'View in run timeline')}
            </button>
          )}
        </div>
      )}
    </div>
  )
}

export type ProcessBlockProps = {
  calls: AgentToolCall[]
  /** 折叠行上的一句话（「正在取证 · 已完成 2/4 阶段」这类）。 */
  label: string
  /** 运行中为真：正在发生的事情不该藏在折叠里。 */
  defaultOpen: boolean
  onInspect?: (call: AgentToolCall) => void
}

/**
 * 执行过程块：跑的时候摊开，跑完自动收成一行。
 *
 * 展开态跟着运行状态走，**直到用户自己点过一次**——之后以他的选择为准。
 * 用一个「覆盖位」而不是把 defaultOpen 塞进 useState 初值：后者在运行结束时
 * 不会收起（初值只读一次），而收起正是「结论上位、过程退场」的那一下。
 *
 * 折叠态与它下面的回答之间用更紧的行距（见 conversation.css 的
 * `[data-process-answer]`），读起来是「一句摘要紧跟着它的答案」。
 */
export function ProcessBlock({
  calls,
  label,
  defaultOpen,
  onInspect,
}: ProcessBlockProps) {
  const { text } = useAgentWorkbenchLanguage()
  const [override, setOverride] = useState<boolean | null>(null)
  const open = override ?? defaultOpen
  if (calls.length === 0 && !defaultOpen) return null

  return (
    <div>
      <button
        type="button"
        className="dsh-process"
        data-open={open || undefined}
        aria-expanded={open}
        onClick={() => setOverride(!open)}
      >
        <span className="dsh-process__label">{label}</span>
        <span className="dsh-process__chevron" aria-hidden="true">
          <ChevronDown size={16} />
        </span>
      </button>
      {open && (
        <div className="dsh-process-body">
          {calls.length === 0 ? (
            <div className="dsh-chat__hint">{text('还没有工具调用。', 'No tool calls yet.')}</div>
          ) : (
            calls.map((call) => (
              <ToolRow key={call.callId} call={call} onInspect={onInspect} />
            ))
          )}
        </div>
      )}
    </div>
  )
}
