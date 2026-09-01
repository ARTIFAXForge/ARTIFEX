import { useMemo, useState } from 'react'
import { ShieldCheck, ShieldX } from 'lucide-react'
import {
  getAgentActionStatusLabel,
  getAgentActionSummaryRows,
  getAgentActionToolLabel,
} from './agentLogic'
import type { AgentAction } from './types'
import { useUiLanguage } from '../../i18n/uiLanguage'

type AgentActionDecisionCardProps = {
  action: AgentAction | null
  isLoading: boolean
  isDeciding: boolean
  error: string | null
  onDecide: (outcome: 'approve' | 'deny', reason?: string) => void
}

export function AgentActionDecisionCard({
  action,
  isLoading,
  isDeciding,
  error,
  onDecide,
}: AgentActionDecisionCardProps) {
  const { locale, text } = useUiLanguage()
  const [reason, setReason] = useState('')
  const rows = useMemo(
    () => (action ? getAgentActionSummaryRows(action, locale) : []),
    [action, locale],
  )

  if (!action) {
    return (
      <section className="agent-run__action" aria-label={text('Agent 操作审批', 'Agent action approval')}>
        <p className="agent-run__input-title">{text('Agent 正在请求操作审批', 'The Agent is requesting approval')}</p>
        <p className="agent-run__notice" role={error ? 'alert' : 'status'}>
          {error ?? (isLoading
            ? text('正在读取服务端生成的脱敏操作摘要…', 'Loading the redacted action summary…')
            : text('审批信息还没送达。稍候片刻，或刷新页面重新读取。', 'Approval details have not arrived. Wait briefly or refresh the page.'))}
        </p>
      </section>
    )
  }

  const isPending = action.status === 'waiting_decision'
  return (
    <section className="agent-run__action" aria-label={text('Agent 操作审批', 'Agent action approval')}>
      <header className="agent-run__action-head">
        <div>
          <p className="agent-run__input-title">
            {isPending ? text('确认 Agent 即将执行的操作', 'Review the action the Agent will execute') : text('Agent 操作审批结果', 'Agent action approval result')}
          </p>
          <p className="agent-run__action-tool">
            {getAgentActionToolLabel(action.tool_name, locale)}
            <code>{action.tool_name}@{action.tool_version}</code>
          </p>
        </div>
        <span className={`agent-run__action-status agent-run__action-status--${action.status}`}>
          R{action.risk_level} · {getAgentActionStatusLabel(action.status, locale)}
        </span>
      </header>

      <dl className="agent-run__action-summary">
        {rows.length === 0 && (
          <div>
            <dt>{text('操作摘要', 'Action summary')}</dt>
            <dd>{text('服务端未提供额外摘要。', 'The server provided no additional summary.')}</dd>
          </div>
        )}
        {rows.map((row) => (
          <div key={row.key}>
            <dt>{row.label}</dt>
            <dd>{row.value}</dd>
          </div>
        ))}
      </dl>

      <p className="agent-run__action-binding">
        {text('审批将绑定', 'Approval is bound to')} Action v{action.action_version} {text('和摘要哈希', 'and summary digest')}
        <code>{action.action_digest.slice(0, 12)}…</code>{text('；内容变化后旧审批不会生效。', '; prior approval is invalid if the content changes.')}
      </p>

      {isPending ? (
        <div className="agent-run__action-decision">
          <label>
            <span>{text('审批说明（可选）', 'Approval note (optional)')}</span>
            <textarea
              rows={2}
              maxLength={1_000}
              value={reason}
              disabled={isDeciding}
              onChange={(event) => setReason(event.target.value)}
              placeholder={text('记录批准或拒绝的原因', 'Record the reason for approval or denial')}
            />
          </label>
          {error && <p className="agent-run__action-error" role="alert">{error}</p>}
          <div className="agent-run__action-buttons">
            <button
              type="button"
              className="agent-run__action-deny"
              disabled={isDeciding}
              onClick={() => onDecide('deny', reason)}
            >
              <ShieldX size={15} aria-hidden="true" />
              {isDeciding ? text('提交中…', 'Submitting…') : text('拒绝操作', 'Deny action')}
            </button>
            <button
              type="button"
              className="agent-run__action-approve"
              disabled={isDeciding}
              onClick={() => onDecide('approve', reason)}
            >
              <ShieldCheck size={15} aria-hidden="true" />
              {isDeciding ? text('提交中…', 'Submitting…') : text('批准并继续', 'Approve and continue')}
            </button>
          </div>
        </div>
      ) : (
        <p className="agent-run__action-result" role="status">
          {action.current_decision_outcome === 'approve'
            ? text('该操作已批准，运行已交回后端继续执行。', 'The action was approved and the backend resumed the run.')
            : action.current_decision_outcome === 'deny'
              ? text('该操作已拒绝，运行已交回后端继续处理拒绝结果。', 'The action was denied and the backend resumed the run with that decision.')
              : text(`当前操作状态：${getAgentActionStatusLabel(action.status)}。`, `Current action status: ${getAgentActionStatusLabel(action.status, locale)}.`)}
        </p>
      )}
    </section>
  )
}
