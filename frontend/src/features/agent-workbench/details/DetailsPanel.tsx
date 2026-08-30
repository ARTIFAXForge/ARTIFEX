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
import './details.css'

const modeLabels: Record<string, string> = {
  ask_me: '逐步确认',
  review_for_me: '代我复核',
  full_access: '完全放行',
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
  const live = run !== null && !isTerminalRunStatus(run.status)
  const elapsedMs = useElapsed(run?.created_at ?? null, live)

  if (run === null) {
    return (
      <div className="dsh-details">
        <div className="dsh-details__head">运行详情</div>
        <div className="dsh-details__empty">
          还没有可查看的运行。发起一次任务后，这里会显示它的身份、预算与连接状态。
        </div>
      </div>
    )
  }

  const effort =
    run.effective_reasoning_effort ?? run.requested_reasoning_effort ?? ''
  const requestedModel = run.requested_model ?? null
  const effectiveModel = run.effective_model ?? null
  const visibleModel = effectiveModel ?? requestedModel ?? '服务端未提供'

  return (
    <div className="dsh-details">
      <div className="dsh-details__head">运行详情</div>
      <div className="dsh-details__body">
        <section className="dsh-details__section">
          <div className="dsh-details__section-title">状态</div>
          <dl className="dsh-details__facts">
            <dt>当前状态</dt>
            <dd>{getAgentRunStatusLabel(run.status)}</dd>
            <dt>已运行</dt>
            <dd>{elapsedMs === null ? '—' : formatElapsed(elapsedMs)}</dd>
            <dt>工具调用</dt>
            <dd>{toolCallCount}</dd>
            {run.terminal_reason !== null && (
              <>
                <dt>结束原因</dt>
                <dd>{run.terminal_reason}</dd>
              </>
            )}
            {run.error_code !== null && (
              <>
                <dt>错误码</dt>
                <dd data-tone="bad">{run.error_code}</dd>
              </>
            )}
          </dl>
        </section>

        <section className="dsh-details__section">
          <div className="dsh-details__section-title">配置</div>
          <dl className="dsh-details__facts">
            <dt>监管模式</dt>
            <dd>
              {modeLabels[run.effective_mode] ?? run.effective_mode}
              {run.effective_mode !== run.requested_mode && (
                <span className="dsh-details__note">
                  （请求的是 {modeLabels[run.requested_mode] ?? run.requested_mode}）
                </span>
              )}
            </dd>
            <dt>模型</dt>
            <dd>
              {visibleModel}
              {requestedModel !== null
                && effectiveModel !== null
                && effectiveModel !== requestedModel && (
                  <span className="dsh-details__note">
                    （请求的是 {requestedModel}）
                  </span>
                )}
            </dd>
            <dt>推理档位</dt>
            <dd>
              {effortLabels[effort as keyof typeof effortLabels] ?? effort}
              {run.requested_reasoning_effort !== null &&
                run.effective_reasoning_effort !==
                  run.requested_reasoning_effort && (
                  <span className="dsh-details__note">
                    （请求的是 {run.requested_reasoning_effort}）
                  </span>
                )}
            </dd>
            <dt>工作流</dt>
            <dd>
              {run.workflow_name}@{run.workflow_version}
            </dd>
          </dl>
        </section>

        <section className="dsh-details__section">
          <div className="dsh-details__section-title">预算</div>
          <div className="dsh-details__budget">{formatBudgetUsage(run)}</div>
          <dl className="dsh-details__facts">
            <dt>回合</dt>
            <dd>
              {run.budget_usage.turns} / {run.budget_limits.max_turns}
            </dd>
            <dt>模型请求</dt>
            <dd>
              {run.budget_usage.llm_requests} /{' '}
              {run.budget_limits.max_llm_requests}
            </dd>
            <dt>工具调用</dt>
            <dd>
              {run.budget_usage.tool_calls} / {run.budget_limits.max_tool_calls}
            </dd>
            <dt>输入 tokens</dt>
            <dd>{run.budget_usage.input_tokens.toLocaleString('zh-CN')}</dd>
            <dt>输出 tokens</dt>
            <dd>{run.budget_usage.output_tokens.toLocaleString('zh-CN')}</dd>
          </dl>
        </section>

        <section className="dsh-details__section">
          <div className="dsh-details__section-title">标识</div>
          <dl className="dsh-details__facts dsh-details__facts--mono">
            <dt>Run</dt>
            <dd>{run.run_id}</dd>
            <dt>Session</dt>
            <dd>{run.session_id}</dd>
            <dt>事件通道</dt>
            <dd data-tone={isAgentStreamDegraded(streamStatus) ? 'bad' : undefined}>
              {getAgentStreamStatusLabel(streamStatus)}
            </dd>
          </dl>
        </section>
      </div>
    </div>
  )
}
