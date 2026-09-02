import { ThemedSelect } from '../../components/forms/ThemedSelect'
import { useCallback, useEffect, useId, useState } from 'react'
import { CircleCheck, CircleX, FlaskConical, RefreshCw } from 'lucide-react'
import { ApiRequestError } from '../../api/client.ts'
import { usePanel } from '../../components/data-display/index.ts'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace.tsx'
import {
  createEvaluationRun,
  evaluationRunStatusLabels,
  evaluationTypeLabels,
  getEvaluationRun,
  isEvaluationRunActive,
  listEvaluationDatasets,
  listEvaluationFailures,
  type EvaluationDataset,
  type EvaluationRun,
  type EvaluationType,
} from './api.ts'
import { useUiLanguage } from '../../i18n/uiLanguage'
import './EvaluationPage.css'

const pageSize = 20
const failuresPageSize = 10
/** 非终态时的回读间隔。评测是后端同步计算，几秒内就该出结果，不需要退避阶梯。 */
const pollIntervalMs = 2000

const evaluationTypeChoices: EvaluationType[] = [
  'jd_parsing',
  'resume_extraction',
  'matching',
  'graph_schema',
  'evolution',
]

export type EvaluationPageProps = {
  /** 路由里的 run id。评测没有列表接口，只有它能让刷新后还找得回刚跑的那次。 */
  runId?: string | undefined
  /** 镜像后端 POST /evaluation/runs 的 analysis.run 守卫。 */
  canRun?: boolean
  onOpenRun: (runId: string | null) => void
}

function describeError(error: unknown, fallback: string, english = false): string {
  if (error instanceof ApiRequestError) {
    if (error.status === 403) return english ? 'Your role cannot start evaluation runs.' : '当前角色没有发起评测的权限。'
    if (error.status === 404) return english ? 'This evaluation run does not exist or has been removed.' : '这次评测记录不存在，可能已被清理。'
    return error.message
  }
  if (error instanceof Error) return error.message
  return fallback
}

function formatMetric(value: number): string {
  // 指标是 0–1 的比率；用百分比展示，但保留两位小数以免把 89.6% 说成 90%。
  return `${(value * 100).toFixed(2)}%`
}

export function EvaluationPage({ runId, canRun = false, onOpenRun }: EvaluationPageProps) {
  const { english, text } = useUiLanguage()
  const visibleTypeLabels: Record<EvaluationType, string> = english ? {
    jd_parsing: 'Job description parsing',
    resume_extraction: 'Resume extraction',
    matching: 'Job matching',
    graph_schema: 'Graph schema',
    evolution: 'Evolution',
  } : evaluationTypeLabels
  const [page, setPage] = useState(1)
  const [datasetType, setDatasetType] = useState<EvaluationType | ''>('')
  const [listToken, setListToken] = useState(0)
  const [selected, setSelected] = useState<EvaluationDataset | null>(null)
  const [modelVersion, setModelVersion] = useState('')
  const [isStarting, setIsStarting] = useState(false)
  const [startError, setStartError] = useState<string | null>(null)
  const [run, setRun] = useState<EvaluationRun | null>(null)
  const [runError, setRunError] = useState<string | null>(null)
  const [failuresPage, setFailuresPage] = useState(1)
  const headingId = useId()

  const loadDatasets = useCallback(
    (signal: AbortSignal) => listEvaluationDatasets({
      page,
      pageSize,
      ...(datasetType ? { datasetType } : {}),
      signal,
    }),
    [page, datasetType],
  )
  const datasets = usePanel(loadDatasets, listToken)

  const loadFailures = useCallback(
    (signal: AbortSignal) => (runId
      ? listEvaluationFailures(runId, { page: failuresPage, pageSize: failuresPageSize, signal })
      : Promise.resolve(null)),
    [runId, failuresPage],
  )
  const failures = usePanel(loadFailures, run?.status === 'succeeded' || run?.status === 'failed' ? 1 : 0)

  /*
   * 非终态就继续回读。定时器只在异步回调里排，effect 体内不同步 setState——
   * 那会触发级联渲染，也是 react-hooks/set-state-in-effect 拦的写法。
   */
  useEffect(() => {
    if (!runId) return

    const controller = new AbortController()
    let cancelled = false
    let timer: number | undefined

    async function poll(id: string) {
      try {
        const next = await getEvaluationRun(id, controller.signal)
        if (cancelled) return
        setRun(next)
        setRunError(null)
        if (isEvaluationRunActive(next.status)) {
          timer = window.setTimeout(() => void poll(id), pollIntervalMs)
        }
      } catch (error: unknown) {
        if (cancelled || controller.signal.aborted) return
        setRunError(describeError(error, text('评测结果读取失败', 'Failed to load evaluation results'), english))
      }
    }

    void poll(runId)

    return () => {
      cancelled = true
      controller.abort()
      if (timer !== undefined) window.clearTimeout(timer)
    }
  }, [english, runId, text])

  async function startRun(dataset: EvaluationDataset) {
    const version = modelVersion.trim() || dataset.prediction_model_version
    setIsStarting(true)
    setStartError(null)
    try {
      const created = await createEvaluationRun({
        datasetId: dataset.dataset_id,
        evaluationType: dataset.evaluation_type,
        modelVersion: version,
      })
      setRun(null)
      setFailuresPage(1)
      onOpenRun(created.runId)
    } catch (error: unknown) {
      setStartError(describeError(error, text('评测没有发起成功', 'Failed to start evaluation'), english))
    } finally {
      setIsStarting(false)
    }
  }

  const items = datasets.data?.items ?? []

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
            onClick={() => setListToken((token) => token + 1)}
          >
            <RefreshCw size={15} aria-hidden="true" />{text('刷新', 'Refresh')}
          </button>
        )}
      />

      <p className="evaluation-page__lead">
        {text(
          '在已注册的不可变数据集上运行确定性评测，读回指标、阈值判定与失败样例。指标全部由后端按 metric_policy_version 计算，这一页只做展示，不在前端推导任何准确率。',
          'Run deterministic evaluations on registered immutable datasets and review metrics, threshold verdicts, and failure cases. All metrics are calculated by the backend under metric_policy_version; this page never derives accuracy in the browser.',
        )}
      </p>

      {datasets.status === 'loading' && (
        <ResourceFeedback tone="loading" title={text('正在读取评测集', 'Loading evaluation datasets')}>{text('请稍候', 'Please wait')}</ResourceFeedback>
      )}
      {datasets.status === 'error' && (
        <ResourceFeedback
          tone="error"
          title={text('评测集不可用', 'Evaluation datasets unavailable')}
          action={<button className="rw-button" type="button" onClick={datasets.reload}>{text('重试', 'Retry')}</button>}
        >
          {datasets.error}
        </ResourceFeedback>
      )}

      {datasets.status === 'ready' && items.length === 0 && (
        <ResourceEmpty
          title={text('没有已注册的评测集', 'No evaluation datasets registered')}
          description={text('评测集由后端注册流程写入，内容不可变；这一页不提供创建入口。', 'Datasets are registered by the backend and are immutable. This page does not create them.')}
        />
      )}

      {datasets.status === 'ready' && items.length > 0 && (
        <>
          <div className="evaluation-filter">
            <label>
              <span>{text('评测类型', 'Evaluation type')}</span>
              <ThemedSelect
                value={datasetType}
                onChange={(event) => {
                  setDatasetType(event.target.value as EvaluationType | '')
                  setPage(1)
                }}
              >
                <option value="">{text('全部类型', 'All types')}</option>
                {evaluationTypeChoices.map((type) => (
                  <option key={type} value={type}>{visibleTypeLabels[type]}</option>
                ))}
              </ThemedSelect>
            </label>
          </div>

          <div className="rw-picker">
            <table aria-label={text('评测集', 'Evaluation datasets')}>
              <thead>
                <tr>
                  <th scope="col"><span>{text('评测集', 'Dataset')}</span></th>
                  <th scope="col"><span>{text('类型', 'Type')}</span></th>
                  <th scope="col" className="is-numeric"><span>{text('样本数', 'Samples')}</span></th>
                  <th scope="col"><span>{text('数据集版本', 'Dataset version')}</span></th>
                  <th scope="col"><span>{text('默认模型版本', 'Default model')}</span></th>
                  <th scope="col"><span>{text('内容摘要', 'Content digest')}</span></th>
                </tr>
              </thead>
              <tbody>
                {items.map((dataset) => (
                  <tr
                    key={dataset.dataset_id}
                    {...(dataset.dataset_id === selected?.dataset_id
                      ? ({ 'aria-current': 'true' } as const)
                      : {})}
                  >
                    <td>
                      <button
                        type="button"
                        className="rw-picker__name"
                        onClick={() => setSelected(dataset)}
                      >
                        {dataset.dataset_name}
                      </button>
                    </td>
                    <td>
                      <span className="rw-picker__pill">
                        {visibleTypeLabels[dataset.evaluation_type]}
                      </span>
                    </td>
                    <td className="is-numeric">{dataset.sample_count}</td>
                    <td className="is-muted">{dataset.dataset_version}</td>
                    <td className="is-muted">{dataset.prediction_model_version}</td>
                    {/* 数据集不可变，sha256 是「同一份语料」的唯一凭据，必须能核对。 */}
                    <td className="is-muted"><code>{dataset.content_sha256.slice(0, 12)}…</code></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <ResourcePagination
            page={datasets.data?.page ?? 1}
            total={datasets.data?.total ?? 0}
            hasNext={datasets.data?.has_next ?? false}
            onPrevious={() => setPage((value) => Math.max(1, value - 1))}
            onNext={() => setPage((value) => value + 1)}
            label={text('评测集分页', 'Evaluation dataset pagination')}
          />

        </>
      )}

      {/* 评测结果深链不依赖数据集列表：空库、加载中或列表出错时也要能打开一次评测结果。 */}
      <div aria-live="polite">
            {datasets.status === 'ready' && items.length > 0 && selected === null && runId === undefined && (
              <p className="evaluation-page__hint">
                {text('从上表选择一个评测集即可发起评测，或直接打开一次已有评测的结果链接。', 'Select a dataset above to start an evaluation, or open a saved evaluation result link directly.')}
              </p>
            )}

            {selected !== null && (
              <section className="rw-detail evaluation-launch" aria-label={text('发起评测', 'Start evaluation')}>
                <header className="rw-detail__head">
                  <div>
                    <span className="rw-detail__kicker">{text('发起评测', 'Start evaluation')}</span>
                    <h2>{selected.dataset_name}</h2>
                  </div>
                </header>
                {selected.description && (
                  <p className="evaluation-launch__summary">{selected.description}</p>
                )}
                {canRun ? (
                  <form
                    className="evaluation-run-form"
                    onSubmit={(event) => {
                      event.preventDefault()
                      void startRun(selected)
                    }}
                  >
                    <label>
                      <span>{text('模型版本', 'Model version')}</span>
                      <input
                        value={modelVersion}
                        placeholder={selected.prediction_model_version}
                        onChange={(event) => setModelVersion(event.target.value)}
                      />
                    </label>
                    <button className="rw-button rw-button--primary" type="submit" disabled={isStarting}>
                      {isStarting ? text('正在发起…', 'Starting…') : text('运行评测', 'Run evaluation')}
                    </button>
                    <small>{text('留空则沿用数据集登记的默认模型版本', 'Leave blank to use the dataset default model')} {selected.prediction_model_version}.</small>
                  </form>
                ) : (
                  <p className="evaluation-run-form__denied">
                    {text('发起评测需要分析运行权限，当前角色只能查看结果。', 'Starting an evaluation requires analysis permission. Your current role can only view results.')}
                  </p>
                )}
                {startError && (
                  <ResourceFeedback tone="error" title={text('发起失败', 'Failed to start')}>{startError}</ResourceFeedback>
                )}
              </section>
            )}

            {runId !== undefined && (
              <RunResult
                runId={runId}
                run={run}
                error={runError}
                failures={failures.data}
                failuresStatus={failures.status}
                failuresError={failures.error}
                onFailuresPrevious={() => setFailuresPage((value) => Math.max(1, value - 1))}
                onFailuresNext={() => setFailuresPage((value) => value + 1)}
                onClose={() => onOpenRun(null)}
                english={english}
              />
            )}
      </div>
    </section>
  )
}

function RunResult({
  runId,
  run,
  error,
  failures,
  failuresStatus,
  failuresError,
  onFailuresPrevious,
  onFailuresNext,
  onClose,
  english,
}: {
  runId: string
  run: EvaluationRun | null
  error: string | null
  failures: import('./api.ts').EvaluationFailurePage | null
  failuresStatus: 'loading' | 'ready' | 'error'
  failuresError: string | null
  onFailuresPrevious: () => void
  onFailuresNext: () => void
  onClose: () => void
  english: boolean
}) {
  const text = (chinese: string, englishText: string) => english ? englishText : chinese
  const visibleTypeLabels: Record<EvaluationType, string> = english ? {
    jd_parsing: 'Job description parsing',
    resume_extraction: 'Resume extraction',
    matching: 'Job matching',
    graph_schema: 'Graph schema',
    evolution: 'Evolution',
  } : evaluationTypeLabels
  const visibleRunStatusLabels = english ? {
    pending: 'Pending',
    running: 'Running',
    succeeded: 'Succeeded',
    failed: 'Failed',
    cancelled: 'Cancelled',
  } : evaluationRunStatusLabels
  if (error !== null) {
    return <ResourceFeedback tone="error" title={text('评测结果不可用', 'Evaluation result unavailable')}>{error}</ResourceFeedback>
  }
  if (run === null) {
    return <ResourceFeedback tone="loading" title={text(`正在读取评测 ${runId}`, `Loading evaluation ${runId}`)}>{text('请稍候', 'Please wait')}</ResourceFeedback>
  }

  const metricNames = [...new Set([
    run.primary_metric,
    ...Object.keys(run.metrics),
    ...Object.keys(run.thresholds),
  ])]

  return (
    <article className="evaluation-run">
      <header>
        <div>
          <span className="evaluation-run__kicker">{text('评测结果', 'Evaluation result')}</span>
          <h2>{visibleTypeLabels[run.evaluation_type]}</h2>
        </div>
        <div className="evaluation-run__head-side">
          <span className="evaluation-run__status" data-status={run.status}>
            {visibleRunStatusLabels[run.status]}
          </span>
          <button className="rw-button rw-button--quiet" type="button" onClick={onClose}>
            {text('关闭', 'Close')}
          </button>
        </div>
      </header>

      {run.passed !== null && (
        <p className={`evaluation-run__verdict${run.passed ? '' : ' is-failed'}`} role="status">
          {run.passed
            ? <><CircleCheck size={16} aria-hidden="true" />{text('全部指标达到阈值', 'All metrics meet their thresholds')}</>
            : <><CircleX size={16} aria-hidden="true" />{text('有指标未达到阈值', 'Some metrics missed their thresholds')}</>}
        </p>
      )}

      {run.error_message && (
        <ResourceFeedback tone="error" title={text('评测执行失败', 'Evaluation failed')}>{run.error_message}</ResourceFeedback>
      )}

      <dl className="rw-detail__facts">
        <div><dt>{text('样本数', 'Samples')}</dt><dd>{run.sample_count}</dd></div>
        <div><dt>{text('模型版本', 'Model version')}</dt><dd>{run.model_version}</dd></div>
        <div><dt>{text('指标口径', 'Metric policy')}</dt><dd>{run.metric_policy_version}</dd></div>
        <div><dt>{text('主指标', 'Primary metric')}</dt><dd>{run.primary_metric}</dd></div>
      </dl>

      <section>
        <h3>{text('指标', 'Metrics')}</h3>
        {metricNames.length === 0 ? (
          <p>{text('这次运行没有返回任何指标。', 'This run returned no metrics.')}</p>
        ) : (
          <div className="evaluation-run__table-wrap">
            <table aria-label={text('评测指标', 'Evaluation metrics')}>
              <thead>
                <tr><th>{text('指标', 'Metric')}</th><th>{text('实测', 'Actual')}</th><th>{text('阈值', 'Threshold')}</th><th>{text('判定', 'Verdict')}</th></tr>
              </thead>
              <tbody>
                {metricNames.map((name) => {
                  const actual = run.metrics[name]
                  const threshold = run.thresholds[name]
                  // 没有阈值的指标只报告，不判定——把「没有标准」显示成「通过」是撒谎。
                  const verdict = actual === undefined || threshold === undefined
                    ? null
                    : actual >= threshold
                  return (
                    <tr key={name} className={name === run.primary_metric ? 'is-primary' : undefined}>
                      <td>{name}{name === run.primary_metric && <em>{text('主指标', 'Primary')}</em>}</td>
                      <td>{actual === undefined ? '—' : formatMetric(actual)}</td>
                      <td>{threshold === undefined ? text('未设阈值', 'Not set') : formatMetric(threshold)}</td>
                      <td>
                        {verdict === null
                          ? <span className="evaluation-run__na">{text('不判定', 'Not evaluated')}</span>
                          : <span data-pass={verdict}>{verdict ? text('达标', 'Passed') : text('未达标', 'Failed')}</span>}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section>
        <h3>{text('失败样例', 'Failure cases')}</h3>
        {failuresStatus === 'loading' && (
          <ResourceFeedback tone="loading" title={text('正在读取失败样例', 'Loading failure cases')}>{text('请稍候', 'Please wait')}</ResourceFeedback>
        )}
        {failuresStatus === 'error' && (
          <ResourceFeedback tone="error" title={text('失败样例不可用', 'Failure cases unavailable')}>{failuresError}</ResourceFeedback>
        )}
        {failuresStatus === 'ready' && (failures?.items.length ?? 0) === 0 && (
          <p>{text('这次运行没有失败样例。', 'This run has no failure cases.')}</p>
        )}
        {failuresStatus === 'ready' && failures && failures.items.length > 0 && (
          <>
            <ul className="evaluation-failures">
              {failures.items.map((failure) => (
                <li key={failure.failure_id}>
                  <div className="evaluation-failures__head">
                    <strong>{failure.case_id}</strong>
                    <em>{failure.error_type}</em>
                  </div>
                  <p>{failure.input_summary}</p>
                  <div className="evaluation-failures__compare">
                    <div>
                      <span>{text('期望', 'Expected')}</span>
                      <pre>{JSON.stringify(failure.expected, null, 2)}</pre>
                    </div>
                    <div>
                      <span>{text('实际', 'Actual')}</span>
                      <pre>{JSON.stringify(failure.actual, null, 2)}</pre>
                    </div>
                  </div>
                  {failure.note && <small>{failure.note}</small>}
                </li>
              ))}
            </ul>
            <ResourcePagination
              page={failures.page}
              total={failures.total}
              hasNext={failures.has_next}
              onPrevious={onFailuresPrevious}
              onNext={onFailuresNext}
              label={text('失败样例分页', 'Failure case pagination')}
            />
          </>
        )}
      </section>
    </article>
  )
}
