import type { AgentRun, AgentStreamStatus } from '../../agent/types'
import {
  formatBudgetUsage,
  getAgentRunStatusLabel,
  getAgentStreamStatusLabel,
  isAgentStreamDegraded,
} from '../../agent/agentLogic'
import { effortLabels } from '../settings/workbenchSettings'
import { formatElapsed, isTerminalRunStatus } from '../workbenchLogic'
import { useElapsed } from '../ui/useElapsed'
import {
  agentEffortLabel,
  agentRunStatusLabel,
  agentStreamStatusLabel,
  useAgentWorkbenchLanguage,
} from '../i18n'
import './details.css'

const modeLabels: Record<string, string> = {
  ask_me: '逐步确认',
  review_for_me: '代我复核',
  full_access: '完全放行',
}

const modeLabelsEnglish: Record<string, string> = {
  ask_me: 'Ask me',
  review_for_me: 'Review for me',
  full_access: 'Full access',
}

export type DetailsPanelProps = {
  run: AgentRun | null
  streamStatus: AgentStreamStatus
  toolCallCount: number
}

/**
 * 运行详情栏。
 *
 * 只放**服务端权威的事实**：Run 快照上的身份、状态、预算用量与两个模式字段，
 * 加上事件通道的连接状态。这里不做任何推导型的「进度百分比」——后端没有 plan
 * 概念，编一个步数出来会让读者以为它是真的。
 *
 * 面板在关闭时保持挂载（宽度 0），所以展开回来时滚动位置与展开态都还在。
 */
export function DetailsPanel({
  run,
  streamStatus,
  toolCallCount,
}: DetailsPanelProps) {
  const { language, locale, text } = useAgentWorkbenchLanguage()
  const live = run !== null && !isTerminalRunStatus(run.status)
  const elapsedMs = useElapsed(run?.created_at ?? null, live)

  if (run === null) {
    return (
      <div className="dsh-details">
        <div className="dsh-details__head">{text('运行详情', 'Run details')}</div>
        <div className="dsh-details__empty">
          {text('还没有可查看的运行。发起一次任务后，这里会显示它的身份、预算与连接状态。', 'No run to inspect yet. Start a task to see its identity, budget, and connection status here.')}
        </div>
      </div>
    )
  }

  const effort =
    run.effective_reasoning_effort ?? run.requested_reasoning_effort ?? ''
  const requestedModel = run.requested_model ?? null
  const effectiveModel = run.effective_model ?? null
  const visibleModel = effectiveModel ?? requestedModel ?? text('服务端未提供', 'Not provided by service')

  return (
    <div className="dsh-details">
      <div className="dsh-details__head">{text('运行详情', 'Run details')}</div>
      <div className="dsh-details__body">
        <section className="dsh-details__section">
          <div className="dsh-details__section-title">{text('状态', 'Status')}</div>
          <dl className="dsh-details__facts">
            <dt>{text('当前状态', 'Current status')}</dt>
            <dd>{agentRunStatusLabel(run.status, language, getAgentRunStatusLabel(run.status))}</dd>
            <dt>{text('已运行', 'Elapsed')}</dt>
            <dd>{elapsedMs === null ? '—' : formatElapsed(elapsedMs)}</dd>
            <dt>{text('工具调用', 'Tool calls')}</dt>
            <dd>{toolCallCount}</dd>
            {run.terminal_reason !== null && (
              <>
                <dt>{text('结束原因', 'Terminal reason')}</dt>
                <dd>{run.terminal_reason}</dd>
              </>
            )}
            {run.error_code !== null && (
              <>
                <dt>{text('错误码', 'Error code')}</dt>
                <dd data-tone="bad">{run.error_code}</dd>
              </>
            )}
          </dl>
        </section>

        <section className="dsh-details__section">
          <div className="dsh-details__section-title">{text('配置', 'Configuration')}</div>
          <dl className="dsh-details__facts">
            <dt>{text('监管模式', 'Supervision')}</dt>
            <dd>
              {(language === 'en-US' ? modeLabelsEnglish : modeLabels)[run.effective_mode] ?? run.effective_mode}
              {run.effective_mode !== run.requested_mode && (
                <span className="dsh-details__note">
                  {text(
                    `（请求的是 ${modeLabels[run.requested_mode] ?? run.requested_mode}）`,
                    `(requested ${modeLabelsEnglish[run.requested_mode] ?? run.requested_mode})`,
                  )}
                </span>
              )}
            </dd>
            <dt>{text('模型', 'Model')}</dt>
            <dd>
              {visibleModel}
              {requestedModel !== null
                && effectiveModel !== null
                && effectiveModel !== requestedModel && (
                  <span className="dsh-details__note">
                    {text(`（请求的是 ${requestedModel}）`, `(requested ${requestedModel})`)}
                  </span>
                )}
            </dd>
            <dt>{text('推理档位', 'Reasoning effort')}</dt>
            <dd>
              {agentEffortLabel(effort, language, effortLabels[effort as keyof typeof effortLabels] ?? effort)}
              {run.requested_reasoning_effort !== null &&
                run.effective_reasoning_effort !==
                  run.requested_reasoning_effort && (
                  <span className="dsh-details__note">
                    {text(`（请求的是 ${run.requested_reasoning_effort}）`, `(requested ${run.requested_reasoning_effort})`)}
                  </span>
                )}
            </dd>
            <dt>{text('工作流', 'Workflow')}</dt>
            <dd>
              {run.workflow_name}@{run.workflow_version}
            </dd>
          </dl>
        </section>

        <section className="dsh-details__section">
          <div className="dsh-details__section-title">{text('预算', 'Budget')}</div>
          <div className="dsh-details__budget">
            {language === 'en-US'
              ? `Turns ${run.budget_usage.turns}/${run.budget_limits.max_turns} · Model calls ${run.budget_usage.llm_requests}/${run.budget_limits.max_llm_requests} · Tool calls ${run.budget_usage.tool_calls}/${run.budget_limits.max_tool_calls}`
              : formatBudgetUsage(run)}
          </div>
          <dl className="dsh-details__facts">
            <dt>{text('回合', 'Turns')}</dt>
            <dd>
              {run.budget_usage.turns} / {run.budget_limits.max_turns}
            </dd>
            <dt>{text('模型请求', 'Model requests')}</dt>
            <dd>
              {run.budget_usage.llm_requests} /{' '}
              {run.budget_limits.max_llm_requests}
            </dd>
            <dt>{text('工具调用', 'Tool calls')}</dt>
            <dd>
              {run.budget_usage.tool_calls} / {run.budget_limits.max_tool_calls}
            </dd>
            <dt>{text('输入 tokens', 'Input tokens')}</dt>
            <dd>{run.budget_usage.input_tokens.toLocaleString(locale)}</dd>
            <dt>{text('输出 tokens', 'Output tokens')}</dt>
            <dd>{run.budget_usage.output_tokens.toLocaleString(locale)}</dd>
          </dl>
        </section>

        <section className="dsh-details__section">
          <div className="dsh-details__section-title">{text('标识', 'Identifiers')}</div>
          <dl className="dsh-details__facts dsh-details__facts--mono">
            <dt>Run</dt>
            <dd>{run.run_id}</dd>
            <dt>Session</dt>
            <dd>{run.session_id}</dd>
            <dt>{text('事件通道', 'Event channel')}</dt>
            <dd data-tone={isAgentStreamDegraded(streamStatus) ? 'bad' : undefined}>
              {agentStreamStatusLabel(streamStatus, language, getAgentStreamStatusLabel(streamStatus))}
            </dd>
          </dl>
        </section>
      </div>
    </div>
  )
}
