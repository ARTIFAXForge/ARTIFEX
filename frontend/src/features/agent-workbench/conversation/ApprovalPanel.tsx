import { useState } from 'react'
import type { AgentAction } from '../../agent/types'
import {
  getAgentActionSummaryRows,
  getAgentActionToolLabel,
} from '../../agent/agentLogic'
import { Button } from '../ui/atoms'
import './composer.css'

export type ApprovalPanelProps = {
  action: AgentAction
  error: string | null
  isPending: boolean
  onDecide: (outcome: 'approve' | 'deny', reason?: string) => void
}

/**
 * R2 审批接管卡。
 *
 * 与追问卡共用同一个座位与外框，只把描边与顶部条换成警示色——需要人来裁决的
 * 时刻应该在余光里就认得出来。
 *
 * 卡片只展示服务端投影出来的 Action 摘要：原始工具入参按设计不出库，
 * 这里给的是可校验的动作摘要、风险层级与两个 SHA-256 摘要。裁决按的是**这一份
 * 投影**（digest + version 一起回传），所以中途变化的动作会被服务端拒绝，
 * 而不是拿旧界面上的判断去批一个新动作。
 *
 * 只在 `waiting_decision` 时挂载：裁决一落地，座位就交还给输入卡——这时该做的
 * 事已经从「裁决」变回「说下一句」，把一张已决策的卡留在那里只是占地方。
 */
export function ApprovalPanel({
  action,
  error,
  isPending,
  onDecide,
}: ApprovalPanelProps) {
  const [reason, setReason] = useState('')
  const rows = getAgentActionSummaryRows(action)

  return (
    <div className="dsh-takeover">
      <div
        className="dsh-takeover__card dsh-approval__card"
        role="group"
        aria-label="等待人工审批"
      >
        <div className="dsh-approval__strip">
          <span className="dsh-approval__dot" aria-hidden="true" />
          <span>等待你的裁决 · 风险层级 R{action.risk_level}</span>
        </div>

        <div className="dsh-approval__body">
          <div className="dsh-approval__headline">
            Agent 请求执行「{getAgentActionToolLabel(action.tool_name)}」
          </div>
          <div className="dsh-approval__meta">
            {action.tool_name}@{action.tool_version} · 动作摘要{' '}
            {action.action_digest.slice(0, 16)}…
          </div>

          {rows.length > 0 && (
            <div className="dsh-approval__rows">
              {rows.map((row) => (
                <div key={row.key} style={{ display: 'contents' }}>
                  <span className="dsh-approval__key">{row.label}</span>
                  <span className="dsh-approval__val">{row.value}</span>
                </div>
              ))}
            </div>
          )}

          <div className="dsh-question__block" style={{ margin: '8px 0 0' }}>
            <div className="dsh-question__field">
              <div className="dsh-question__field-mirror" aria-hidden="true">
                {reason === '' ? '可选：说明裁决理由' : `${reason}\n`}
              </div>
              <textarea
                className="dsh-question__field-input"
                value={reason}
                placeholder="可选：说明裁决理由"
                aria-label="裁决理由"
                rows={1}
                disabled={isPending}
                onChange={(event) => setReason(event.target.value)}
              />
            </div>
          </div>

          {error !== null && (
            <div
              className="dsh-takeover__feedback"
              role="alert"
              style={{ textAlign: 'left' }}
            >
              {error}
            </div>
          )}
        </div>

        <div className="dsh-approval__actions">
          <Button
            variant="danger"
            size="sm"
            disabled={isPending}
            onClick={() => onDecide('deny', reason)}
          >
            驳回
          </Button>
          <Button
            variant="primary"
            size="sm"
            disabled={isPending}
            onClick={() => onDecide('approve', reason)}
          >
            {isPending ? '提交中…' : '批准执行'}
          </Button>
        </div>
      </div>
    </div>
  )
}
