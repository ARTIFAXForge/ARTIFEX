import { useState } from 'react'
import type { AgentAction } from '../../agent/types'
import {
  getAgentActionSummaryRows,
  getAgentActionToolLabel,
} from '../../agent/agentLogic'
import { Button } from '../ui/atoms'
import { agentErrorText, useAgentWorkbenchLanguage } from '../i18n'
import './composer.css'

export type ApprovalPanelProps = {
  action: AgentAction
  error: string | null
  isPending: boolean
  onDecide: (outcome: 'approve' | 'deny', reason?: string) => void
}

const actionFieldLabelsEnglish: Record<string, string> = {
  name: 'Name',
  source_type: 'Source type',
  base_url: 'Address',
  license: 'License',
  trust_level: 'Trust level',
  description: 'Description',
  source_id: 'Source ID',
  source: 'Source',
  submitted_count: 'Submitted',
  total_character_count: 'Total characters',
  items: 'Items',
  job_id: 'Role ID',
  job_version_id: 'Role version ID',
  job_name: 'Role name',
  version: 'Version',
  review_status: 'Review status',
  skill_count: 'Skills',
  resume_id: 'Resume ID',
  match_id: 'Match ID',
  field: 'Field',
  region: 'Region',
  time_window: 'Time range',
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
  const { isEnglish, text } = useAgentWorkbenchLanguage()
  const [reason, setReason] = useState('')
  const rows = getAgentActionSummaryRows(action).map((row) => ({
    ...row,
    label: isEnglish ? actionFieldLabelsEnglish[row.key] ?? row.key : row.label,
    value: isEnglish
      ? row.value === '是' ? 'Yes' : row.value === '否' ? 'No' : row.value === '未提供' ? 'Not provided' : row.value
      : row.value,
  }))

  return (
    <div className="dsh-takeover">
      <div
        className="dsh-takeover__card dsh-approval__card"
        role="group"
        aria-label={text('等待人工审批', 'Waiting for approval')}
      >
        <div className="dsh-approval__strip">
          <span className="dsh-approval__dot" aria-hidden="true" />
          <span>{text('等待你的裁决', 'Your decision is required')} · {text('风险层级', 'Risk level')} R{action.risk_level}</span>
        </div>

        <div className="dsh-approval__body">
          <div className="dsh-approval__headline">
            {isEnglish
              ? `Agent requests permission to run “${action.tool_name}”`
              : `Agent 请求执行「${getAgentActionToolLabel(action.tool_name)}」`}
          </div>
          <div className="dsh-approval__meta">
            {action.tool_name}@{action.tool_version} · {text('动作摘要', 'Action digest')}{' '}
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
                {reason === '' ? text('可选：说明裁决理由', 'Optional: explain your decision') : `${reason}\n`}
              </div>
              <textarea
                className="dsh-question__field-input"
                value={reason}
                placeholder={text('可选：说明裁决理由', 'Optional: explain your decision')}
                aria-label={text('裁决理由', 'Decision reason')}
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
              {agentErrorText(error, isEnglish ? 'en-US' : 'zh-CN', 'Could not submit the approval decision.')}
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
            {text('驳回', 'Deny')}
          </Button>
          <Button
            variant="primary"
            size="sm"
            disabled={isPending}
            onClick={() => onDecide('approve', reason)}
          >
            {isPending ? text('提交中…', 'Submitting…') : text('批准执行', 'Approve')}
          </Button>
        </div>
      </div>
    </div>
  )
}
