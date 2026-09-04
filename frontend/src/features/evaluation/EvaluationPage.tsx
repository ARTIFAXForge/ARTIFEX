import { useCallback, useId, useState } from 'react'
import { AlertTriangle, CircleCheck, CircleX, FlaskConical, RefreshCw } from 'lucide-react'
import { ApiRequestError } from '../../api/client.ts'
import { ThemedSelect } from '../../components/forms/ThemedSelect'
import { usePanel } from '../../components/data-display/index.ts'
import {
  ResourceDrawer,
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace.tsx'
import {
  acceptancePhaseLabels,
  acceptancePhaseLabelsEn,
  acceptanceRunStatusLabels,
  acceptanceRunStatusLabelsEn,
  createAcceptanceRun,
  getAcceptanceCapabilities,
  getAcceptanceRun,
  isAcceptanceRunActive,
  listAcceptanceRuns,
  type AcceptancePhase,
  type AcceptancePhaseCapability,
  type AcceptanceRun,
  type AcceptanceRunDetail,
  type AcceptanceRunPage,
} from './api.ts'
import { useUiLanguage } from '../../i18n/uiLanguage'
import { useReliablePolling } from './useReliablePolling.ts'
import './EvaluationPage.css'

const runsPageSize = 20
const failuresPageSize = 10
const diagnosticsPreviewCount = 50
/** 一次运行是分钟级的真实模型调用，进度按条回写；3 秒一轮既看得到变化又不打爆接口。 */
const pollIntervalMs = 3000

export type EvaluationPageProps = {
  /** 路由里的 run id：结果抽屉的深链，刷新后还找得回刚打开的那次运行。 */
  runId?: string | undefined
  /** 镜像后端 POST /evaluation/acceptance/runs 的 analysis.run 守卫。 */
  canRun?: boolean
  onOpenRun: (runId: string | null) => void
}

type PhaseChoice = {
  /** 空串表示全量；否则是 sample_limits 里的一个数。 */
  sampleLimit: string
  /** 空串表示沿用该阶段场景的默认模型。 */
  model: string
  /** 输入时暂存字符串，允许用户清空后重填；发起前再校验为 1–40 的整数。 */
  concurrency: string
}

type TextFn = (chinese: string, english: string) => string

function describeError(error: unknown, fallback: string, english: boolean): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) return english ? 'Your role cannot start evaluation runs.' : '当前角色没有发起评测的权限。'
    if (error.status === 404) return english ? 'This evaluation run does not exist or has been removed.' : '这次评测记录不存在，可能已被清理。'
    // 409 有两种：当前工作空间已有评测在跑、模型不在允许列表。后端消息已经说清楚，原样给出。
    return error.message
  }
  if (error instanceof Error) return error.message
  return fallback
}

/** metrics 里全是 0–1 的比率；计数类字段后端不会放进来，所以这里可以放心乘 100。 */
function formatRate(value: number): string {
  return `${(value * 100).toFixed(2)}%`
}

function formatTime(value: string | null, english: boolean): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString(english ? 'en-US' : 'zh-CN', { hour12: false })
}

function defaultChoice(capability: AcceptancePhaseCapability): PhaseChoice {
  // 默认抽最小的样本：全量一次是上百次真实模型调用，必须由用户明确选择。
  return {
    sampleLimit: String(capability.total_cases > 0 ? Math.min(10, capability.total_cases) : ''),
    model: capability.default_model ?? '',
    concurrency: String(capability.default_concurrency),
  }
}

function modelLabel(run: AcceptanceRun): string {
  return run.effective_model ?? run.requested_model ?? '—'
}

export function EvaluationPage({ runId, canRun = false, onOpenRun }: EvaluationPageProps) {
  const { english, text } = useUiLanguage()
  const headingId = useId()
  const runsHeadingId = useId()
  const phaseLabels = english ? acceptancePhaseLabelsEn : acceptancePhaseLabels
  const statusLabels = english ? acceptanceRunStatusLabelsEn : acceptanceRunStatusLabels

  const [capabilitiesToken, setCapabilitiesToken] = useState(0)
  const loadCapabilities = useCallback(
    (signal: AbortSignal) => getAcceptanceCapabilities(signal),
    [],
  )
  const capabilities = usePanel(loadCapabilities, capabilitiesToken)

  const [runsPage, setRunsPage] = useState(1)
  const [runsToken, setRunsToken] = useState(0)
  const [choices, setChoices] = useState<Partial<Record<AcceptancePhase, PhaseChoice>>>({})
  const [startingPhase, setStartingPhase] = useState<AcceptancePhase | null>(null)
  const [startError, setStartError] = useState<string | null>(null)
  const [failuresPage, setFailuresPage] = useState(1)

  const describeRunsError = useCallback(
    (error: unknown) => describeError(error, english ? 'Failed to load evaluation runs' : '评测运行列表读取失败', english),
    [english],
  )
  const describeDetailError = useCallback(
    (error: unknown) => describeError(error, english ? 'Failed to load evaluation results' : '评测结果读取失败', english),
    [english],
  )
  const pageHasActiveRun = useCallback(
    (page: AcceptanceRunPage) => page.items.some((item) => isAcceptanceRunActive(item.status)),
    [],
  )
  const runIsActive = useCallback(
    (run: AcceptanceRunDetail) => isAcceptanceRunActive(run.status),
    [],
  )
  const loadLatestRuns = useCallback(
    (signal: AbortSignal) => listAcceptanceRuns({ page: 1, pageSize: runsPageSize, signal }),
    [],
  )
  const loadVisibleRuns = useCallback(
    (signal: AbortSignal) => listAcceptanceRuns({ page: runsPage, pageSize: runsPageSize, signal }),
    [runsPage],
  )
  const loadRunDetail = useCallback(
    (signal: AbortSignal) => getAcceptanceRun(runId as string, signal),
    [runId],
  )
  const latestRunsQuery = useReliablePolling({
    key: 'latest',
    intervalMs: pollIntervalMs,
    refreshToken: runsToken,
    fetcher: loadLatestRuns,
    shouldPoll: pageHasActiveRun,
    describeError: describeRunsError,
  })
  const visibleRunsQuery = useReliablePolling({
    key: runsPage === 1 ? null : `page:${runsPage}`,
    enabled: runsPage !== 1,
    intervalMs: pollIntervalMs,
    refreshToken: runsToken,
    fetcher: loadVisibleRuns,
    shouldPoll: pageHasActiveRun,
    describeError: describeRunsError,
  })
  const detailQuery = useReliablePolling({
    key: runId ?? null,
    enabled: runId !== undefined,
    intervalMs: pollIntervalMs,
    fetcher: loadRunDetail,
    shouldPoll: runIsActive,
    describeError: describeDetailError,
  })

  async function startRun(capability: AcceptancePhaseCapability) {
    const choice = choices[capability.phase] ?? defaultChoice(capability)
    const concurrency = Number(choice.concurrency)
    const maxConcurrency = capabilities.data?.max_concurrency ?? 40
    if (!Number.isInteger(concurrency) || concurrency < 1 || concurrency > maxConcurrency) {
      setStartError(text(`并发数必须是 1 到 ${maxConcurrency} 之间的整数。`, `Concurrency must be an integer from 1 to ${maxConcurrency}.`))
      return
    }
    setStartingPhase(capability.phase)
    setStartError(null)
    try {
      const run = await createAcceptanceRun({
        phase: capability.phase,
        sampleLimit: choice.sampleLimit ? Number(choice.sampleLimit) : null,
        model: choice.model || null,
        concurrency,
      })
      setRunsPage(1)
      setRunsToken((token) => token + 1)
      setFailuresPage(1)
      onOpenRun(run.run_id)
    } catch (error: unknown) {
      setStartError(describeError(error, english ? 'Failed to start evaluation' : '评测没有发起成功', english))
    } finally {
      setStartingPhase(null)
    }
  }

  function openRun(id: string | null) {
    setFailuresPage(1)
    onOpenRun(id)
  }

  const capabilityData = capabilities.data
  const runsQuery = runsPage === 1 ? latestRunsQuery : visibleRunsQuery
  const runsData = runsQuery.data
  const runsError = runsQuery.error
  const latestRuns = latestRunsQuery.data?.items ?? null
  const latestByPhase = new Map<AcceptancePhase, AcceptanceRun>()
  for (const run of latestRuns ?? []) {
    if (!latestByPhase.has(run.phase)) latestByPhase.set(run.phase, run)
  }
  const activeRun = (latestRuns ?? []).find((run) => isAcceptanceRunActive(run.status)) ?? null
  const capabilityActive = latestRuns === null
    ? capabilityData?.phases.find((capability) => capability.active_run_id !== null) ?? null
    : null
  const activeRunId = activeRun?.run_id ?? capabilityActive?.active_run_id ?? null
  const activePhase = activeRun?.phase ?? capabilityActive?.phase ?? null
  const runsStatus: 'loading' | 'ready' | 'error' = runsData === null
    ? (runsError === null ? 'loading' : 'error')
    : 'ready'
  const visibleDetail = detailQuery.data?.run_id === runId ? detailQuery.data : null

  return (
    <section className="resource-page evaluation-page" aria-labelledby={headingId}>
      <ResourcePageHeader
        icon={FlaskConical}
        headingId={headingId}
        eyebrow={text('标准与治理', 'Standards and governance')}
        title={text('评测', 'Evaluation')}
        actions={(
          <button
            className="rw-button rw-button--quiet"
            type="button"
            onClick={() => {
              setCapabilitiesToken((token) => token + 1)
              setRunsToken((token) => token + 1)
            }}
          >
            <RefreshCw size={15} aria-hidden="true" />{text('刷新', 'Refresh')}
          </button>
        )}
      />

      <p className="evaluation-page__lead">
        {text(
          '三个按钮各自真调生产抽取器跑冻结金标（XH-202621），再用冻结语义评分器判分；每次运行可以选择样本数、模型和并发数。同一时间只能运行一项评测，进度显示在卡片上，结果在右侧抽屉里查看。',
          'Each button runs the production extractors over the frozen XH-202621 gold set and grades the result with the frozen semantic scorer. Choose the sample size, model, and concurrency for each run. Only one evaluation can run at a time; progress shows on the card and results open in a side drawer.',
        )}
      </p>

      <section className="evaluation-phases" aria-label={text('发起评测', 'Start an evaluation')}>
        {capabilities.status === 'loading' && (
          <ResourceFeedback tone="loading" title={text('正在读取评测能力', 'Loading evaluation capabilities')}>{text('请稍候', 'Please wait')}</ResourceFeedback>
        )}
        {capabilities.status === 'error' && (
          <ResourceFeedback
            tone="error"
            title={text('评测能力不可用', 'Evaluation capabilities unavailable')}
            action={<button className="rw-button" type="button" onClick={capabilities.reload}>{text('重试', 'Retry')}</button>}
          >
            {capabilities.error}
          </ResourceFeedback>
        )}
        {capabilities.status === 'ready' && capabilityData && !capabilityData.dataset_available && (
          <ResourceFeedback tone="error" title={text('冻结验收数据集不可用', 'Frozen acceptance dataset unavailable')}>
            {capabilityData.unavailable_reason ?? text('后端读不到冻结验收数据集。', 'The backend cannot read the frozen acceptance dataset.')}
          </ResourceFeedback>
        )}
        {capabilities.status === 'ready' && capabilityData?.dataset_available && (
          <>
            <p className="evaluation-phases__dataset">
              <span>{text('冻结数据集', 'Frozen dataset')}</span>
              <code>{capabilityData.dataset_id ?? '—'}</code>
              <span>{text('版本', 'Version')} {capabilityData.dataset_version ?? '—'}</span>
              <span>{text('评分策略', 'Scoring policy')} {capabilityData.policy_version}</span>
            </p>
            <p className="evaluation-phases__stability-warning" role="note">
              <AlertTriangle size={17} aria-hidden="true" />
              {text(
                '为保证评测稳定，请不要在评测时使用其他功能',
                'To keep evaluation stable, do not use other features while an evaluation is running.',
              )}
            </p>
            <div className="evaluation-phases__grid">
              {capabilityData.phases.map((capability) => (
                <PhaseCard
                  key={capability.phase}
                  capability={capability}
                  choice={choices[capability.phase] ?? defaultChoice(capability)}
                  sampleLimits={capabilityData.sample_limits}
                  maxConcurrency={capabilityData.max_concurrency}
                  canRun={canRun}
                  starting={startingPhase === capability.phase}
                  startingAny={startingPhase !== null}
                  latestRun={latestByPhase.get(capability.phase) ?? null}
                  activeRunId={activeRunId}
                  activePhase={activePhase}
                  phaseLabel={phaseLabels[capability.phase]}
                  statusLabels={statusLabels}
                  english={english}
                  onChoiceChange={(next) => setChoices((current) => ({ ...current, [capability.phase]: next }))}
                  onStart={() => void startRun(capability)}
                  onOpenRun={openRun}
                  text={text}
                />
              ))}
            </div>
            {latestRunsQuery.error !== null && (
              <ResourceFeedback
                tone={latestRunsQuery.data === null ? 'error' : 'notice'}
                title={latestRunsQuery.paused
                  ? text('卡片自动刷新已暂停', 'Card auto-refresh paused')
                  : text('卡片刷新暂时失败', 'Card refresh temporarily failed')}
                action={<button className="rw-button" type="button" onClick={latestRunsQuery.retry}>{text('重试', 'Retry')}</button>}
              >
                {latestRunsQuery.error}
              </ResourceFeedback>
            )}
            {startError && (
              <ResourceFeedback tone="error" title={text('发起失败', 'Failed to start')}>{startError}</ResourceFeedback>
            )}
            {!canRun && (
              <p className="evaluation-phases__denied">
                {text('发起评测需要分析运行权限，当前角色只能查看运行与结果。', 'Starting an evaluation requires analysis permission. Your current role can only view runs and results.')}
              </p>
            )}
          </>
        )}
      </section>

      <section className="evaluation-runs" aria-labelledby={runsHeadingId}>
        <header className="evaluation-runs__head">
          <h2 id={runsHeadingId}>{text('评测运行', 'Evaluation runs')}</h2>
          <button className="rw-button rw-button--quiet" type="button" onClick={() => setRunsToken((token) => token + 1)}>
            {text('刷新列表', 'Refresh list')}
          </button>
        </header>
        {runsStatus === 'loading' && (
          <ResourceFeedback tone="loading" title={text('正在读取评测运行', 'Loading evaluation runs')}>{text('请稍候', 'Please wait')}</ResourceFeedback>
        )}
        {runsStatus === 'error' && (
          <ResourceFeedback
            tone="error"
            title={text('评测运行列表不可用', 'Evaluation runs unavailable')}
            action={<button className="rw-button" type="button" onClick={runsQuery.retry}>{text('重试', 'Retry')}</button>}
          >
            {runsError}
          </ResourceFeedback>
        )}
        {runsStatus === 'ready' && runsError !== null && (
          <ResourceFeedback
            tone="notice"
            title={runsQuery.paused
              ? text('自动刷新已暂停', 'Automatic refresh paused')
              : text('自动刷新暂时失败', 'Automatic refresh temporarily failed')}
            action={<button className="rw-button rw-button--quiet" type="button" onClick={runsQuery.retry}>{text('立即重试', 'Retry now')}</button>}
          >
            {runsError}
          </ResourceFeedback>
        )}
        {runsStatus === 'ready' && runsData && runsData.items.length === 0 && (
          <ResourceEmpty
            title={text('还没有评测运行', 'No evaluation runs yet')}
            description={text('从上面三张卡片选样本数和模型后发起，运行会在这里排队、显示进度并给出判定。', 'Pick a sample size and model on one of the cards above to start. Runs queue here with live progress and a verdict.')}
            headingLevel={3}
          />
        )}
        {runsStatus === 'ready' && runsData && runsData.items.length > 0 && (
          <>
            <div className="evaluation-run__table-wrap">
              <table aria-label={text('评测运行列表', 'Evaluation run list')}>
                <thead>
                  <tr>
                    <th scope="col">{text('阶段', 'Phase')}</th>
                    <th scope="col">{text('状态', 'Status')}</th>
                    <th scope="col">{text('进度', 'Progress')}</th>
                    <th scope="col">{text('样本', 'Sample')}</th>
                    <th scope="col">{text('模型', 'Model')}</th>
                    <th scope="col">{text('并发', 'Concurrency')}</th>
                    <th scope="col">{text('主指标', 'Primary metric')}</th>
                    <th scope="col">{text('判定', 'Verdict')}</th>
                    <th scope="col">{text('发起时间', 'Started')}</th>
                    <th scope="col"><span className="evaluation-visually-hidden">{text('操作', 'Actions')}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {runsData.items.map((run) => {
                    const value = run.metrics[run.primary_metric]
                    const threshold = run.thresholds[run.primary_metric]
                    return (
                      <tr key={run.run_id} {...(run.run_id === runId ? ({ 'aria-current': 'true' } as const) : {})}>
                        <td>{phaseLabels[run.phase]}</td>
                        <td><span className="evaluation-run__status" data-status={run.status}>{statusLabels[run.status]}</span></td>
                        <td><ProgressCell run={run} text={text} /></td>
                        <td><SampleBadge run={run} text={text} /></td>
                        <td className="is-muted"><code>{modelLabel(run)}</code></td>
                        <td>{run.concurrency}</td>
                        <td>
                          {value === undefined
                            ? <span className="evaluation-run__na">—</span>
                            : <>{formatRate(value)}{threshold !== undefined && <em>{text('阈值', 'Threshold')} {formatRate(threshold)}</em>}</>}
                        </td>
                        <td><Verdict passed={run.passed} text={text} /></td>
                        <td className="is-muted">{formatTime(run.created_at, english)}</td>
                        <td>
                          <button className="rw-button rw-button--quiet" type="button" onClick={() => openRun(run.run_id)}>
                            {isAcceptanceRunActive(run.status) ? text('查看进度', 'View progress') : text('查看结果', 'View result')}
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <ResourcePagination
              page={runsData.page}
              total={runsData.total}
              hasNext={runsData.has_next}
              onPrevious={() => setRunsPage((value) => Math.max(1, value - 1))}
              onNext={() => setRunsPage((value) => value + 1)}
              label={text('评测运行分页', 'Evaluation run pagination')}
            />
          </>
        )}
      </section>

      {runId !== undefined && (
        <ResourceDrawer
          eyebrow={text('评测结果', 'Evaluation result')}
          title={visibleDetail ? `${phaseLabels[visibleDetail.phase]} · ${visibleDetail.run_id}` : runId}
          labelledBy="evaluation-run-drawer-title"
          onClose={() => onOpenRun(null)}
          className="evaluation-drawer"
        >
          <RunResult
            runId={runId}
            detail={visibleDetail}
            error={detailQuery.error}
            pollingPaused={detailQuery.paused}
            onRetry={detailQuery.retry}
            failuresPage={failuresPage}
            onFailuresPrevious={() => setFailuresPage((value) => Math.max(1, value - 1))}
            onFailuresNext={() => setFailuresPage((value) => value + 1)}
            phaseLabels={phaseLabels}
            statusLabels={statusLabels}
            english={english}
            text={text}
          />
        </ResourceDrawer>
      )}
    </section>
  )
}

function PhaseCard({
  capability,
  choice,
  sampleLimits,
  maxConcurrency,
  canRun,
  starting,
  startingAny,
  latestRun,
  activeRunId,
  activePhase,
  phaseLabel,
  statusLabels,
  english,
  onChoiceChange,
  onStart,
  onOpenRun,
  text,
}: {
  capability: AcceptancePhaseCapability
  choice: PhaseChoice
  sampleLimits: number[]
  maxConcurrency: number
  canRun: boolean
  starting: boolean
  startingAny: boolean
  latestRun: AcceptanceRun | null
  activeRunId: string | null
  activePhase: AcceptancePhase | null
  phaseLabel: string
  statusLabels: Record<AcceptanceRun['status'], string>
  english: boolean
  onChoiceChange: (next: PhaseChoice) => void
  onStart: () => void
  onOpenRun: (runId: string | null) => void
  text: TextFn
}) {
  const titleId = useId()
  const sampleId = useId()
  const modelId = useId()
  const concurrencyId = useId()
  const concurrencyHelpId = useId()
  const limits = sampleLimits.filter((value) => value > 0 && value < capability.total_cases)
  const ownsActiveRun = activeRunId !== null && activePhase === capability.phase
  const latestActive = ownsActiveRun
    && latestRun !== null
    && latestRun.run_id === activeRunId
    && isAcceptanceRunActive(latestRun.status)
  const concurrency = Number(choice.concurrency)
  const concurrencyInvalid = !Number.isInteger(concurrency)
    || concurrency < 1
    || concurrency > maxConcurrency
  const busy = activeRunId !== null
  const noModels = capability.available_models.length === 0
  const latestValue = latestRun ? latestRun.metrics[latestRun.primary_metric] : undefined

  return (
    <article className="evaluation-phase-card" aria-labelledby={titleId} data-phase={capability.phase}>
      <header className="evaluation-phase-card__head">
        <h3 id={titleId}>{phaseLabel}</h3>
        <span className="evaluation-phase-card__count">{text(`${capability.total_cases} 条冻结样本`, `${capability.total_cases} frozen cases`)}</span>
      </header>

      {/* 本阶段的进度 / 最近一次结果就地显示，不用去列表里找；点开才进抽屉看细节。 */}
      <div
        className="evaluation-phase-card__latest"
        data-state={ownsActiveRun ? 'active' : latestRun ? 'done' : 'none'}
        aria-label={text(`${phaseLabel}最近一次运行`, `Latest ${phaseLabel} run`)}
      >
        <span className="evaluation-phase-card__latest-kicker">
          {ownsActiveRun ? text('进行中', 'In progress') : text('最近一次', 'Latest run')}
        </span>
        {!ownsActiveRun && latestRun === null && (
          <span className="is-muted">{text('还没有运行过', 'No runs yet')}</span>
        )}
        {ownsActiveRun && latestActive && latestRun && <ProgressCell run={latestRun} text={text} />}
        {ownsActiveRun && !latestActive && (
          <span className="is-muted">{text('这项评测正在排队或运行', 'This evaluation is queued or running')}</span>
        )}
        {!ownsActiveRun && latestRun && (
          <>
            <span className="evaluation-run__status" data-status={latestRun.status}>{statusLabels[latestRun.status]}</span>
            {latestValue !== undefined && <strong>{formatRate(latestValue)}</strong>}
            <Verdict passed={latestRun.passed} text={text} />
            <SampleBadge run={latestRun} text={text} />
            <span className="is-muted">{formatTime(latestRun.finished_at ?? latestRun.created_at, english)}</span>
          </>
        )}
        {(ownsActiveRun || latestRun) && (
          <button
            className="rw-button rw-button--quiet evaluation-phase-card__open"
            type="button"
            onClick={() => onOpenRun(ownsActiveRun ? activeRunId : latestRun?.run_id ?? null)}
          >
            {ownsActiveRun ? text('查看进度', 'View progress') : text('查看结果', 'View result')}
          </button>
        )}
      </div>

      <p className="evaluation-phase-card__desc">{capability.description}</p>
      <dl className="evaluation-phase-card__facts">
        <div>
          <dt>{text('门槛', 'Gate')}</dt>
          <dd><code>{capability.metric_name}</code> ≥ {formatRate(capability.threshold)}</dd>
        </div>
        <div>
          <dt>{text('LLM 场景', 'LLM scenario')}</dt>
          <dd><code>{capability.profile_scenario}</code></dd>
        </div>
      </dl>
      <div className="evaluation-phase-card__controls">
        <label htmlFor={sampleId}>
          <span>{text('样本数', 'Sample size')}</span>
          <ThemedSelect
            id={sampleId}
            value={choice.sampleLimit}
            onValueChange={(value) => onChoiceChange({ ...choice, sampleLimit: value })}
            disabled={!canRun || busy || startingAny}
          >
            {limits.map((limit) => (
              <option key={limit} value={String(limit)}>{text(`前 ${limit} 条（抽样）`, `First ${limit} (sample)`)}</option>
            ))}
            <option value="">{text(`全量 ${capability.total_cases} 条`, `All ${capability.total_cases} cases`)}</option>
          </ThemedSelect>
        </label>
        <label htmlFor={modelId}>
          <span>{text('评测模型', 'Evaluation model')}</span>
          <ThemedSelect
            id={modelId}
            value={choice.model}
            onValueChange={(value) => onChoiceChange({ ...choice, model: value })}
            disabled={!canRun || busy || startingAny || noModels}
          >
            {noModels && <option value="">{text('没有可用模型', 'No model available')}</option>}
            {capability.available_models.map((option) => (
              <option key={option.id} value={option.id}>
                {option.id === capability.default_model ? text(`${option.label}（默认）`, `${option.label} (default)`) : option.label}
              </option>
            ))}
          </ThemedSelect>
        </label>
        <label htmlFor={concurrencyId}>
          <span>{text('并发数', 'Concurrency')}</span>
          <input
            id={concurrencyId}
            type="number"
            min={1}
            max={maxConcurrency}
            step={1}
            value={choice.concurrency}
            aria-describedby={concurrencyHelpId}
            aria-invalid={concurrencyInvalid}
            onChange={(event) => onChoiceChange({ ...choice, concurrency: event.target.value })}
            disabled={!canRun || busy || startingAny}
          />
          <small id={concurrencyHelpId} className={concurrencyInvalid ? 'is-error' : undefined}>
            {concurrencyInvalid
              ? text(`请输入 1 到 ${maxConcurrency} 之间的整数。`, `Enter an integer from 1 to ${maxConcurrency}.`)
              : text(`可配置范围 1–${maxConcurrency}`, `Configurable range: 1–${maxConcurrency}`)}
          </small>
        </label>
      </div>
      <div className="evaluation-phase-card__actions">
        {canRun && (
          <button
            className="rw-button rw-button--primary"
            type="button"
            disabled={startingAny || busy || noModels || concurrencyInvalid}
            onClick={onStart}
          >
            {starting
              ? text('正在发起…', 'Starting…')
              : ownsActiveRun
                ? text('运行中…', 'Running…')
                : busy
                  ? text('其他评测运行中', 'Another evaluation is running')
                  : startingAny
                    ? text('正在发起…', 'Starting…')
                    : text('开始评测', 'Start evaluation')}
          </button>
        )}
        {choice.sampleLimit === '' && canRun && !busy && !startingAny && (
          <span className="evaluation-phase-card__warning">
            {text('全量运行是上百次真实模型调用，分钟级耗时并产生费用。', 'A full run makes hundreds of real model calls, takes minutes and costs tokens.')}
          </span>
        )}
      </div>
    </article>
  )
}

function ProgressCell({ run, text }: { run: AcceptanceRun; text: TextFn }) {
  const total = Math.max(run.total_cases, 0)
  const completed = Math.min(run.completed_cases, total)
  const percent = total > 0 ? Math.round((completed / total) * 100) : 0
  return (
    <div className="evaluation-progress">
      <div
        className="evaluation-progress__bar"
        role="progressbar"
        aria-label={text('评测进度', 'Evaluation progress')}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={completed}
        data-status={run.status}
      >
        <span style={{ width: `${percent}%` }} />
      </div>
      <span className="evaluation-progress__text">
        {completed}/{total}
        {run.failed_cases > 0 && <em>{text(`${run.failed_cases} 失败`, `${run.failed_cases} failed`)}</em>}
      </span>
    </div>
  )
}

function SampleBadge({ run, text }: { run: AcceptanceRun; text: TextFn }) {
  if (run.is_sampled) {
    return <span className="evaluation-badge evaluation-badge--sample">{text(`抽样 · 前 ${run.sample_limit ?? 0} 条`, `Sample · first ${run.sample_limit ?? 0}`)}</span>
  }
  return <span className="evaluation-badge">{text('全量', 'Full set')}</span>
}

function Verdict({ passed, text }: { passed: boolean | null; text: TextFn }) {
  if (passed === null) return <span className="evaluation-run__na">{text('未判定', 'Pending')}</span>
  return <span data-pass={passed}>{passed ? text('达标', 'Passed') : text('未达标', 'Failed')}</span>
}

function RunResult({
  runId,
  detail,
  error,
  pollingPaused,
  onRetry,
  failuresPage,
  onFailuresPrevious,
  onFailuresNext,
  phaseLabels,
  statusLabels,
  english,
  text,
}: {
  runId: string
  detail: AcceptanceRunDetail | null
  error: string | null
  pollingPaused: boolean
  onRetry: () => void
  failuresPage: number
  onFailuresPrevious: () => void
  onFailuresNext: () => void
  phaseLabels: Record<AcceptancePhase, string>
  statusLabels: Record<AcceptanceRun['status'], string>
  english: boolean
  text: TextFn
}) {
  if (error !== null && detail === null) {
    return <ResourceFeedback tone="error" title={text('评测结果不可用', 'Evaluation result unavailable')} action={<button className="rw-button" type="button" onClick={onRetry}>{text('重试', 'Retry')}</button>}>{error}</ResourceFeedback>
  }
  if (detail === null) {
    return <ResourceFeedback tone="loading" title={text(`正在读取评测 ${runId}`, `Loading evaluation ${runId}`)}>{text('请稍候', 'Please wait')}</ResourceFeedback>
  }

  const primaryValue = detail.metrics[detail.primary_metric]
  const primaryThreshold = detail.thresholds[detail.primary_metric]
  const secondaryMetrics = Object.entries(detail.metrics).filter(([name]) => name !== detail.primary_metric)
  const componentScores = extractComponentScores(detail.report)
  const failuresTotal = detail.failures.length
  const failuresStart = (failuresPage - 1) * failuresPageSize
  const visibleFailures = detail.failures.slice(failuresStart, failuresStart + failuresPageSize)
  const active = isAcceptanceRunActive(detail.status)

  return (
    <article className="evaluation-run" aria-label={text('评测结果', 'Evaluation result')}>
      {error !== null && (
        <ResourceFeedback
          tone="notice"
          title={pollingPaused
            ? text('结果自动刷新已暂停', 'Result auto-refresh paused')
            : text('结果刷新暂时失败', 'Result refresh temporarily failed')}
          action={<button className="rw-button rw-button--quiet" type="button" onClick={onRetry}>{text('立即重试', 'Retry now')}</button>}
        >
          {error}
        </ResourceFeedback>
      )}
      <div className="evaluation-run__meta">
        <span className="evaluation-run__status" data-status={detail.status}>{statusLabels[detail.status]}</span>
        <SampleBadge run={detail} text={text} />
        <span className="is-muted">{phaseLabels[detail.phase]}</span>
      </div>

      {detail.is_sampled && (
        <p className="evaluation-run__sample-note" role="note">
          {text(`这是抽样运行（前 ${detail.sample_limit ?? 0} 条），成绩只代表这份样本，不能当正式成绩引用。`, `This is a sampled run (first ${detail.sample_limit ?? 0} cases). The score only describes this sample and must not be cited as an official result.`)}
        </p>
      )}

      {detail.passed !== null && (
        <p className={`evaluation-run__verdict${detail.passed ? '' : ' is-failed'}`} role="status">
          {detail.passed
            ? <><CircleCheck size={16} aria-hidden="true" />{text('主指标达到阈值', 'The primary metric meets its threshold')}</>
            : <><CircleX size={16} aria-hidden="true" />{text('主指标未达到阈值', 'The primary metric misses its threshold')}</>}
        </p>
      )}

      {detail.error_message && (
        <ResourceFeedback tone="error" title={text('评测执行失败', 'Evaluation failed')}>{detail.error_message}</ResourceFeedback>
      )}

      {active && (
        <section>
          <h3>{text('进度', 'Progress')}</h3>
          <ProgressCell run={detail} text={text} />
          <ul className="evaluation-run__phases">
            {detail.progress.map((item) => (
              <li key={item.phase}>
                <span>{phaseLabels[item.phase]}</span>
                <span>{item.finished}/{item.total}</span>
                {item.failed > 0 && <em>{text(`${item.failed} 失败`, `${item.failed} failed`)}</em>}
              </li>
            ))}
          </ul>
          <p className="evaluation-run__note">{text('每 3 秒刷新一次；可以关掉抽屉，进度也会显示在卡片和列表里。', 'Refreshes every 3 seconds; you can close the drawer, progress also shows on the card and in the list.')}</p>
        </section>
      )}

      <dl className="rw-detail__facts">
        <div><dt>{text('数据集', 'Dataset')}</dt><dd><code>{detail.dataset_id}</code> {detail.dataset_version}</dd></div>
        <div><dt>{text('评分策略', 'Scoring policy')}</dt><dd><code>{detail.metric_policy_version}</code></dd></div>
        <div><dt>{text('LLM 场景', 'LLM scenario')}</dt><dd><code>{detail.profile_scenario}</code></dd></div>
        <div><dt>{text('请求模型', 'Requested model')}</dt><dd><code>{detail.requested_model ?? text('场景默认', 'Scenario default')}</code></dd></div>
        <div><dt>{text('实际模型', 'Effective model')}</dt><dd><code>{detail.effective_model ?? '—'}</code></dd></div>
        <div><dt>{text('并发数', 'Concurrency')}</dt><dd>{detail.concurrency}</dd></div>
        <div><dt>{text('完成 / 总数', 'Completed / total')}</dt><dd>{detail.completed_cases} / {detail.total_cases}{detail.failed_cases > 0 && <em className="evaluation-run__failed-count">{text(`${detail.failed_cases} 条推理失败`, `${detail.failed_cases} inference failures`)}</em>}</dd></div>
        <div><dt>{text('开始 / 结束', 'Started / finished')}</dt><dd>{formatTime(detail.started_at, english)} → {formatTime(detail.finished_at, english)}</dd></div>
      </dl>

      <section>
        <h3>{text('指标', 'Metrics')}</h3>
        {primaryValue === undefined && secondaryMetrics.length === 0 ? (
          <p>{active ? text('运行结束后才有指标。', 'Metrics appear once the run finishes.') : text('这次运行没有返回任何指标。', 'This run returned no metrics.')}</p>
        ) : (
          <div className="evaluation-run__table-wrap">
            <table aria-label={text('评测指标', 'Evaluation metrics')}>
              <thead>
                <tr><th>{text('指标', 'Metric')}</th><th>{text('实测', 'Actual')}</th><th>{text('阈值', 'Threshold')}</th><th>{text('判定', 'Verdict')}</th></tr>
              </thead>
              <tbody>
                <tr className="is-primary">
                  <td>{detail.primary_metric}<em>{text('主指标', 'Primary')}</em></td>
                  <td>{primaryValue === undefined ? '—' : formatRate(primaryValue)}</td>
                  <td>{primaryThreshold === undefined ? text('未设阈值', 'Not set') : formatRate(primaryThreshold)}</td>
                  <td><Verdict passed={detail.passed} text={text} /></td>
                </tr>
                {secondaryMetrics.map(([name, value]) => (
                  <tr key={name}>
                    <td>{name}</td>
                    <td>{formatRate(value)}</td>
                    <td>{text('未设阈值', 'Not set')}</td>
                    {/* 没有阈值的指标只报告，不判定——把「没有标准」显示成「通过」是撒谎。 */}
                    <td><span className="evaluation-run__na">{text('不判定', 'Not evaluated')}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {componentScores.length > 0 && (
          <div className="evaluation-run__table-wrap evaluation-run__components">
            <table aria-label={text('分项均分', 'Component averages')}>
              <thead><tr><th>{text('分项', 'Component')}</th><th>{text('均分', 'Average')}</th></tr></thead>
              <tbody>
                {componentScores.map(([name, value]) => (
                  <tr key={name}><td>{name}</td><td>{formatRate(value)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section>
        <h3>{text('失败样例', 'Failure cases')}</h3>
        {failuresTotal === 0 ? (
          <p>{active ? text('运行结束后才有失败样例。', 'Failure cases appear once the run finishes.') : text('这次运行没有失败样例。', 'This run has no failure cases.')}</p>
        ) : (
          <>
            <ul className="evaluation-failures">
              {visibleFailures.map((failure) => (
                <li key={failure.case_id}>
                  <div className="evaluation-failures__head">
                    <strong>{failure.case_id}</strong>
                    {failure.score !== null && <span>{text('得分', 'Score')} {formatRate(failure.score)}</span>}
                    {failure.missing_prediction && <em>{text('没有预测结果', 'Missing prediction')}</em>}
                    {failure.error_type && <em>{failure.error_type}</em>}
                  </div>
                  {failure.error && <p className="evaluation-failures__error">{failure.error}</p>}
                  {Object.keys(failure.components).length > 0 && (
                    <dl className="evaluation-failures__components">
                      {Object.entries(failure.components).map(([name, value]) => (
                        <div key={name}><dt>{name}</dt><dd>{formatRate(value)}</dd></div>
                      ))}
                    </dl>
                  )}
                </li>
              ))}
            </ul>
            <ResourcePagination
              page={failuresPage}
              total={failuresTotal}
              hasNext={failuresStart + failuresPageSize < failuresTotal}
              onPrevious={onFailuresPrevious}
              onNext={onFailuresNext}
              label={text('失败样例分页', 'Failure case pagination')}
            />
          </>
        )}
      </section>

      {detail.unmapped_diagnostics.length > 0 && (
        <section>
          <h3>{text('未映射表述', 'Unmapped surface forms')}</h3>
          <p className="evaluation-run__note">
            {text('这些表述不在冻结同义词表里，评分器按错误计；下面最多列出 50 条。', 'These surface forms are outside the frozen alias table and were scored as misses; at most 50 are listed.')}
          </p>
          <div className="evaluation-run__table-wrap">
            <table aria-label={text('未映射表述', 'Unmapped surface forms')}>
              <thead>
                <tr><th>{text('样本', 'Case')}</th><th>{text('字段', 'Field')}</th><th>{text('类型', 'Kind')}</th><th>{text('表述', 'Surface form')}</th></tr>
              </thead>
              <tbody>
                {detail.unmapped_diagnostics.slice(0, diagnosticsPreviewCount).map((item, index) => (
                  <tr key={`${item.case_id ?? index}-${item.field ?? ''}-${item.surface_form ?? index}`}>
                    <td>{item.case_id ?? '—'}</td>
                    <td>{item.field ?? '—'}</td>
                    <td>{item.kind ?? '—'}</td>
                    <td>{item.surface_form ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

    </article>
  )
}

function extractComponentScores(report: Record<string, unknown> | null): [string, number][] {
  const raw = report?.component_scores
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return []
  return Object.entries(raw as Record<string, unknown>)
    .filter((entry): entry is [string, number] => typeof entry[1] === 'number' && Number.isFinite(entry[1]))
}
