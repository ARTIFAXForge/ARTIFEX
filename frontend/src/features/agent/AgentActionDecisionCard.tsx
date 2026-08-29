import { useMemo, useState } from 'react'
import { ShieldCheck, ShieldX } from 'lucide-react'
import {
  getAgentActionStatusLabel,
  getAgentActionSummaryRows,
  getAgentActionToolLabel,
} from './agentLogic'
import type { AgentAction } from './types'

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
  const [reason, setReason] = useState('')
  const rows = useMemo(
    () => (action ? getAgentActionSummaryRows(action) : []),
    [action],
  )

  if (!action) {
    return (
      <section className="agent-run__action" aria-label="Agent 操作审批">
        <p className="agent-run__input-title">Agent 正在请求操作审批</p>
        <p className="agent-run__notice" role={error ? 'alert' : 'status'}>
          {error ?? (isLoading
            ? '正在读取服务端生成的脱敏操作摘要…'
            : '审批信息还没送达。稍候片刻，或刷新页面重新读取。')}
        </p>
      </section>
    )
  }

  const isPending = action.status === 'waiting_decision'
  return (
    <section className="agent-run__action" aria-label="Agent 操作审批">
      <header className="agent-run__action-head">
        <div>
          <p className="agent-run__input-title">
            {isPending ? '确认 Agent 即将执行的操作' : 'Agent 操作审批结果'}
          </p>
          <p className="agent-run__action-tool">
            {getAgentActionToolLabel(action.tool_name)}
            <code>{action.tool_name}@{action.tool_version}</code>
          </p>
        </div>
        <span className={`agent-run__action-status agent-run__action-status--${action.status}`}>
          R{action.risk_level} · {getAgentActionStatusLabel(action.status)}
        </span>
      </header>

      <dl className="agent-run__action-summary">
        {rows.length === 0 && (
          <div>
            <dt>操作摘要</dt>
            <dd>服务端未提供额外摘要。</dd>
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
        审批将绑定 Action v{action.action_version} 和摘要哈希
        <code>{action.action_digest.slice(0, 12)}…</code>；内容变化后旧审批不会生效。
      </p>

      {isPending ? (
        <div className="agent-run__action-decision">
          <label>
            <span>审批说明（可选）</span>
            <textarea
              rows={2}
              maxLength={1_000}
              value={reason}
              disabled={isDeciding}
              onChange={(event) => setReason(event.target.value)}
              placeholder="记录批准或拒绝的原因"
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
              {isDeciding ? '提交中…' : '拒绝操作'}
            </button>
            <button
              type="button"
              className="agent-run__action-approve"
              disabled={isDeciding}
              onClick={() => onDecide('approve', reason)}
            >
              <ShieldCheck size={15} aria-hidden="true" />
              {isDeciding ? '提交中…' : '批准并继续'}
            </button>
          </div>
        </div>
      ) : (
        <p className="agent-run__action-result" role="status">
          {action.current_decision_outcome === 'approve'
            ? '该操作已批准，运行已交回后端继续执行。'
            : action.current_decision_outcome === 'deny'
              ? '该操作已拒绝，运行已交回后端继续处理拒绝结果。'
              : `当前操作状态：${getAgentActionStatusLabel(action.status)}。`}
        </p>
      )}
    </section>
  )
}
