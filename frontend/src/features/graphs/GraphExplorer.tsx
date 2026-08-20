import {
  useEffect,
  useState,
  type FormEvent,
} from 'react'
import {
  RefreshCw,
  Search,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePagination,
} from '../../components/workspace/ResourceWorkspace'
import {
  getOccupationFields,
  type OccupationField,
} from '../fields/api'
import {
  getJobs,
  type JobSummary,
  type JobPage,
} from '../jobs/api'
import {
  getFieldGraph,
  getJobGraph,
} from './api'
import { GraphCanvas } from './GraphCanvas'
import {
  buildGraphAxisLegend,
  jobLevelLabels,
  type GraphExplorerView,
} from './graphAxis'
import {
  buildGraphSnapshotFromData,
  selectDefaultField,
  type GraphExplorerQueryKind,
} from './graphExplorerLogic'
import {
  buildGraphModel,
  type GraphViewNode,
} from './graphModel'
import type {
  GraphSnapshotExport,
  JsonObject,
} from './types'
import './GraphExplorer.css'

type AsyncState<T> =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; data: T }
  | { status: 'error'; message: string }

export type GraphExplorerProps = {
  graphField?: string
  graphJobId?: string
  onOpenOverview?: () => void
  onOpenField?: (field: string) => void
  onOpenJob?: (jobId: string) => void
  onManualQuery: (kind: GraphExplorerQueryKind, identifier: string) => void
}

function getErrorMessage(error: unknown, resource: string): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }
  if (error instanceof TypeError) {
    return `无法连接${resource}服务，请确认后端服务已启动`
  }
  if (error instanceof Error) return error.message
  return `加载${resource}时发生未知错误`
}

function jobTitle(job: JobSummary): string {
  return job.job_name || job.normalized_name || job.job_id
}

function jobMeta(job: JobSummary): string {
  const field = job.field || '未归类领域'
  const level = jobLevelLabels[job.level] ?? job.level
  return `${field} · ${level} · 置信度 ${Math.round(job.confidence * 100)}%`
}

function readRecordString(
  record: JsonObject | null | undefined,
  keys: string[],
): string | null {
  for (const key of keys) {
    const value = record?.[key]
    if (typeof value === 'string' && value.trim()) return value.trim()
  }
  return null
}

function graphNodeIdentifier(node: GraphViewNode): string | null {
  if (node.kind === 'Field') {
    return readRecordString(node.properties, ['code', 'field_code'])
  }
  if (node.kind === 'Job') {
    return readRecordString(node.properties, ['job_id', 'id'])
  }
  return null
}

export function GraphExplorer({
  graphField,
  graphJobId,
  onOpenOverview,
  onOpenField,
  onOpenJob,
  onManualQuery,
}: GraphExplorerProps) {
  const [fallbackSource, setFallbackSource] =
    useState<GraphExplorerQueryKind>('field')
  const [fallbackFieldCode, setFallbackFieldCode] = useState('')
  const [fallbackJobId, setFallbackJobId] = useState('')
  const [selectedJob, setSelectedJob] = useState<JobSummary | null>(null)
  const graphSource: GraphExplorerQueryKind = graphJobId
    ? 'job'
    : graphField
      ? 'field'
      : fallbackSource
  const selectedFieldCode = graphField ?? fallbackFieldCode
  const selectedJobId = graphJobId ?? fallbackJobId

  const [fieldsState, setFieldsState] = useState<AsyncState<OccupationField[]>>({
    status: 'loading',
  })
  const [graphState, setGraphState] = useState<AsyncState<GraphSnapshotExport>>({
    status: 'idle',
  })
  const [graphRetry, setGraphRetry] = useState(0)
  const [activeView, setActiveView] = useState<GraphExplorerView>('technology')
  const [activeSkill, setActiveSkill] = useState<GraphViewNode | null>(null)
  const [focusedNodeId, setFocusedNodeId] = useState<string | null>(null)
  const [jobListQuery, setJobListQuery] = useState('')
  const [jobPage, setJobPage] = useState(1)
  const [jobsState, setJobsState] = useState<AsyncState<JobPage>>({
    status: 'loading',
  })
  const [jobsRetry, setJobsRetry] = useState(0)
  const [manualKind, setManualKind] = useState<GraphExplorerQueryKind>('job')
  const [manualIdentifier, setManualIdentifier] = useState('')
  const [manualError, setManualError] = useState('')

  useEffect(() => {
    const controller = new AbortController()

    void getOccupationFields({
      page: 1,
      pageSize: 100,
      signal: controller.signal,
    }).then((page) => {
      if (controller.signal.aborted) return
      setFieldsState({ status: 'success', data: page.items })
      if (!graphField && !graphJobId) {
        const preferred = selectDefaultField(page.items)
        setFallbackFieldCode((current) => (
          page.items.some((field) => field.code === current)
            ? current
            : preferred?.code ?? ''
        ))
      }
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) {
        setFieldsState({
          status: 'error',
          message: getErrorMessage(error, '领域'),
        })
      }
    })

    return () => controller.abort()
  }, [graphField, graphJobId])

  useEffect(() => {
    if (graphSource !== 'field' || !selectedFieldCode) return

    const controller = new AbortController()

    void getJobs({
      page: jobPage,
      pageSize: 100,
      field: selectedFieldCode,
      signal: controller.signal,
    }).then((page) => {
      if (!controller.signal.aborted) setJobsState({ status: 'success', data: page })
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) {
        setJobsState({
          status: 'error',
          message: getErrorMessage(error, '岗位'),
        })
      }
    })

    return () => controller.abort()
  }, [graphSource, jobPage, jobsRetry, selectedFieldCode])

  useEffect(() => {
    const identifier = graphSource === 'job'
      ? selectedJobId
      : selectedFieldCode
    if (!identifier) return

    const controller = new AbortController()
    void Promise.resolve().then(() => {
      if (!controller.signal.aborted) setGraphState({ status: 'loading' })
    })
    const request = graphSource === 'job'
      ? getJobGraph(identifier, controller.signal)
      : getFieldGraph(identifier, controller.signal)

    void request.then((data) => {
      if (!controller.signal.aborted) {
        setGraphState({
          status: 'success',
          data: buildGraphSnapshotFromData(graphSource, data, identifier),
        })
      }
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) {
        setGraphState({
          status: 'error',
          message: getErrorMessage(
            error,
            graphSource === 'job' ? '岗位图谱' : '领域图谱',
          ),
        })
      }
    })

    return () => controller.abort()
  }, [graphRetry, graphSource, selectedFieldCode, selectedJobId])

  const fields = fieldsState.status === 'success' ? fieldsState.data : []
  const graphModel = graphState.status === 'success'
    ? buildGraphModel(graphState.data)
    : null
  const skillNodes = graphSource === 'job' && graphModel
    ? graphModel.nodes.filter((node) => node.kind === 'Skill')
    : []
  const normalizedJobListQuery = jobListQuery.trim().toLocaleLowerCase('zh-CN')
  const visibleJobs = jobsState.status === 'success'
    ? jobsState.data.items.filter((job) => (
      !normalizedJobListQuery
      || `${jobTitle(job)} ${jobMeta(job)}`
        .toLocaleLowerCase('zh-CN')
        .includes(normalizedJobListQuery)
    ))
    : []
  const legend = graphModel
    ? buildGraphAxisLegend(graphModel, activeView)
    : []
  const fieldRecord = graphModel?.nodes.find((node) => node.kind === 'Field')?.properties ?? null
  const jobRecord = graphModel?.nodes.find((node) => node.kind === 'Job')?.properties ?? null
  const resolvedFieldCode = selectedFieldCode
    || readRecordString(fieldRecord, ['code', 'field_code'])
    || readRecordString(jobRecord, ['field_code', 'field'])
    || ''
  const selectedField = fields.find((field) => field.code === resolvedFieldCode) ?? null
  const resolvedFieldName = selectedField?.display_name
    ?? readRecordString(fieldRecord, ['display_name', 'name', 'field_name', 'label', 'code'])
    ?? resolvedFieldCode
  const resolvedJobName = selectedJob?.job_id === selectedJobId
    ? jobTitle(selectedJob)
    : readRecordString(jobRecord, ['name', 'job_name', 'normalized_name', 'job_id'])
      ?? selectedJobId

  function handleFieldChange(value: string) {
    if (!value) return
    setActiveSkill(null)
    setFocusedNodeId(null)
    setJobListQuery('')
    setJobPage(1)
    if (onOpenField) {
      onOpenField(value)
      return
    }
    setGraphState({ status: 'loading' })
    setFallbackFieldCode(value)
    setFallbackJobId('')
    setSelectedJob(null)
    setFallbackSource('field')
  }

  function handleJobSelect(job: JobSummary) {
    setActiveSkill(null)
    setFocusedNodeId(null)
    if (onOpenJob) {
      onOpenJob(job.job_id)
      return
    }
    setGraphState({ status: 'loading' })
    setFallbackJobId(job.job_id)
    setSelectedJob(job)
    setFallbackSource('job')
  }

  function handleManualSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const identifier = manualIdentifier.trim()
    if (!identifier) {
      setManualError(manualKind === 'job' ? '请输入岗位 ID' : '请输入领域代码')
      return
    }
    setManualError('')
    onManualQuery(manualKind, identifier)
  }

  function handleNodeDrillDown(node: GraphViewNode): boolean {
    const identifier = graphNodeIdentifier(node)
    if (!identifier) return false
    if (node.kind === 'Field' && onOpenField) {
      onOpenField(identifier)
      return true
    }
    if (node.kind === 'Job' && onOpenJob) {
      onOpenJob(identifier)
      return true
    }
    return false
  }

  function handleSkillSelect(skill: GraphViewNode) {
    setActiveSkill(skill)
    setFocusedNodeId(skill.id)
  }

  function clearActiveSkill() {
    setActiveSkill(null)
    setFocusedNodeId(null)
  }

  return (
    <div className="graph-explorer">
      <nav className="graphs-breadcrumb" aria-label="图谱下钻路径">
        <button type="button" onClick={onOpenOverview}>全景</button>
        {resolvedFieldCode && (
          <>
            <span aria-hidden="true">›</span>
            <select
              className="graphs-breadcrumb__field-select"
              aria-label={`选择图谱领域，当前为${resolvedFieldName}`}
              title={resolvedFieldCode}
              aria-current={!selectedJobId && !activeSkill ? 'page' : undefined}
              value={resolvedFieldCode}
              disabled={fieldsState.status !== 'success' || fields.length === 0}
              onChange={(event) => handleFieldChange(event.target.value)}
            >
              {!fields.some((field) => field.code === resolvedFieldCode) && (
                <option value={resolvedFieldCode}>{resolvedFieldName}</option>
              )}
              {fields.map((field) => (
                <option key={field.code} value={field.code}>
                  {field.display_name}
                </option>
              ))}
            </select>
          </>
        )}
        {selectedJobId && (
          <>
            <span aria-hidden="true">›</span>
            <button
              type="button"
              title={selectedJobId}
              aria-current={!activeSkill ? 'page' : undefined}
              onClick={() => {
                clearActiveSkill()
                onOpenJob?.(selectedJobId)
              }}
            >
              {resolvedJobName}
            </button>
          </>
        )}
        {activeSkill && (
          <>
            <span aria-hidden="true">›</span>
            <button
              type="button"
              aria-current="page"
              onClick={clearActiveSkill}
            >
              {activeSkill.label}
            </button>
          </>
        )}
      </nav>

      <header className="graph-explorer__heading">
        <div>
          <span className="graph-explorer__eyebrow">Live graph slice</span>
          <h2 id="graph-explorer-heading">
            {graphSource === 'job' ? '实时岗位切片' : '实时领域切片'}
          </h2>
          <p>沿领域、岗位和技能逐层下钻，图谱轴与呈现方式在每一层保持可切换。</p>
        </div>
        <span className="graph-explorer__source-note">
          {graphSource === 'job' ? 'GET /graphs/jobs/{jobId}' : 'GET /graphs/fields/{field}'}
        </span>
      </header>

      <div className="graph-explorer__layout">
        <aside className="graph-explorer__sidebar" aria-label="图谱下钻导航">
          <section className="graph-explorer__panel" aria-labelledby="graph-source-heading">
            <header className="graph-explorer__panel-heading">
              <div>
                <span>{graphSource === 'field' ? '岗位下钻' : '技能下钻'}</span>
                <h3 id="graph-source-heading">
                  {graphSource === 'field' ? '选择岗位' : '选择技能点'}
                </h3>
              </div>
              <small>{graphSource === 'field' ? resolvedFieldName : resolvedJobName}</small>
            </header>

            {graphSource === 'field' && (
              <div className="graph-explorer__source-content">
                <div className="graph-explorer__source-heading">
                  <span>岗位入口</span>
                  <span className="graph-explorer__source-heading-actions">
                    {jobsState.status === 'success' && <small>{jobsState.data.total} 项</small>}
                    {jobsState.status === 'success' && jobsState.data.total > 12 && (
                      <label className="graph-explorer__inline-search">
                        <Search size={13} aria-hidden="true" />
                        <span className="sr-only">筛选岗位列表</span>
                        <input
                          type="search"
                          aria-label="筛选岗位列表"
                          placeholder="筛选岗位"
                          value={jobListQuery}
                          onChange={(event) => setJobListQuery(event.target.value)}
                        />
                      </label>
                    )}
                  </span>
                </div>
                {jobsState.status === 'loading' && (
                  <ResourceFeedback tone="loading">正在读取岗位列表……</ResourceFeedback>
                )}
                {jobsState.status === 'error' && (
                  <ResourceFeedback
                    tone="error"
                    title="岗位列表读取失败"
                    action={(
                      <button
                        type="button"
                        onClick={() => {
                          setJobsState({ status: 'loading' })
                          setJobsRetry((value) => value + 1)
                        }}
                      >
                        <RefreshCw size={13} aria-hidden="true" /> 重试
                      </button>
                    )}
                  >
                    {jobsState.message}
                  </ResourceFeedback>
                )}
                {jobsState.status === 'success' && jobsState.data.items.length === 0 && (
                  <ResourceEmpty
                    headingLevel={4}
                    title="当前领域没有岗位"
                    description="该领域暂时没有可下钻的岗位节点。"
                  />
                )}
                {jobsState.status === 'success' && jobsState.data.items.length > 0 && visibleJobs.length === 0 && (
                  <ResourceEmpty
                    headingLevel={4}
                    title="没有匹配岗位"
                    description="换一个岗位名称或关键词试试。"
                  />
                )}
                {jobsState.status === 'success' && visibleJobs.length > 0 && (
                  <>
                    <ul className="graph-explorer__drilldown-list graph-explorer__job-list">
                      {visibleJobs.map((job) => (
                        <li key={job.job_id}>
                          <button
                            type="button"
                            className={selectedJobId === job.job_id ? 'is-selected' : undefined}
                            aria-pressed={selectedJobId === job.job_id}
                            onClick={() => handleJobSelect(job)}
                          >
                            <strong>{jobTitle(job)}</strong>
                            <span>{jobMeta(job)}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                    {(jobsState.data.page > 1 || jobsState.data.has_next) && (
                      <ResourcePagination
                        page={jobsState.data.page}
                        total={jobsState.data.total}
                        hasNext={jobsState.data.has_next}
                        label="图谱岗位分页"
                        onPrevious={() => {
                          setJobsState({ status: 'loading' })
                          setJobPage((page) => Math.max(1, page - 1))
                        }}
                        onNext={() => {
                          setJobsState({ status: 'loading' })
                          setJobPage((page) => page + 1)
                        }}
                      />
                    )}
                  </>
                )}
              </div>
            )}

            {graphSource === 'job' && (
              <div className="graph-explorer__source-content">
                <div className="graph-explorer__source-heading">
                  <span>技能点入口</span>
                  {graphState.status === 'success' && <small>{skillNodes.length} 项</small>}
                </div>
                {graphState.status === 'loading' && (
                  <ResourceFeedback tone="loading">正在读取技能节点……</ResourceFeedback>
                )}
                {graphState.status === 'success' && skillNodes.length === 0 && (
                  <ResourceEmpty
                    headingLevel={4}
                    title="当前岗位没有技能点"
                    description="图谱投影暂未返回可下钻的技能节点。"
                  />
                )}
                {graphState.status === 'success' && skillNodes.length > 0 && (
                  <ul className="graph-explorer__drilldown-list graph-explorer__skill-list">
                    {skillNodes.map((skill) => (
                      <li key={skill.id}>
                        <button
                          type="button"
                          className={activeSkill?.id === skill.id ? 'is-selected' : undefined}
                          aria-pressed={activeSkill?.id === skill.id}
                          onClick={() => handleSkillSelect(skill)}
                        >
                          <strong>{skill.label}</strong>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            <details className="graph-explorer__advanced">
              <summary>按真实 ID 直达</summary>
              <p>知道岗位 ID 或领域代码时可跳过上层目录，直接打开对应实时切片。</p>
              <form onSubmit={handleManualSubmit}>
                <label>
                  <span>查询对象</span>
                  <select
                    value={manualKind}
                    onChange={(event) => {
                      setManualKind(event.target.value as GraphExplorerQueryKind)
                      setManualError('')
                    }}
                  >
                    <option value="job">岗位切片</option>
                    <option value="field">领域切片</option>
                  </select>
                </label>
                <label>
                  <span>{manualKind === 'job' ? '岗位 ID' : '领域代码'}</span>
                  <input
                    value={manualIdentifier}
                    placeholder={manualKind === 'job' ? '例如 job_ai_engineer' : '例如 artificial_intelligence'}
                    onChange={(event) => {
                      setManualIdentifier(event.target.value)
                      setManualError('')
                    }}
                  />
                </label>
                <button type="submit">打开实时切片</button>
              </form>
              {manualError && <p className="graph-explorer__form-error" role="alert">{manualError}</p>}
            </details>
          </section>
        </aside>

        <div className="graph-explorer__divider" aria-hidden="true" />

        <section className="graph-explorer__graph" aria-labelledby="graph-live-heading">
          <header className="graph-explorer__graph-heading">
            <div>
              <span className="graph-explorer__eyebrow">
                {graphSource === 'job' ? 'Job projection' : 'Field projection'}
              </span>
              <h3 id="graph-live-heading">
                {graphSource === 'job' ? resolvedJobName : resolvedFieldName}
              </h3>
            </div>
            {graphState.status === 'success' && (
              <div className="graph-explorer__canvas-dock">
                <div className="graph-explorer__view-switch" role="group" aria-label="图谱颜色维度">
                  <button
                    type="button"
                    aria-pressed={activeView === 'technology'}
                    className={activeView === 'technology' ? 'is-active' : undefined}
                    onClick={() => setActiveView('technology')}
                  >
                    按技术栈
                  </button>
                  <button
                    type="button"
                    aria-pressed={activeView === 'level'}
                    className={activeView === 'level' ? 'is-active' : undefined}
                    onClick={() => setActiveView('level')}
                  >
                    按级别
                  </button>
                </div>
                <span className="graph-explorer__canvas-stats" aria-live="polite">
                  {graphModel?.nodes.length.toLocaleString() ?? 0} 个节点 · {graphModel?.edges.length.toLocaleString() ?? 0} 条关系
                </span>
              </div>
            )}
          </header>

          {!selectedFieldCode && !selectedJobId && (
            <ResourceEmpty
              headingLevel={4}
              title="请选择图谱切片"
              description="从全景进入领域，或使用岗位直达入口。"
            />
          )}
          {graphState.status === 'loading' && (
            <ResourceFeedback tone="loading">正在读取实时图谱结构……</ResourceFeedback>
          )}
          {graphState.status === 'error' && (
            <ResourceFeedback
              tone="error"
              title="实时图谱读取失败"
              action={(
                <button
                  type="button"
                  onClick={() => setGraphRetry((value) => value + 1)}
                >
                  <RefreshCw size={13} aria-hidden="true" /> 重试
                </button>
              )}
            >
              {graphState.message}
            </ResourceFeedback>
          )}
          {graphState.status === 'success' && (
            <div className="graph-explorer__canvas-frame">
              <div className="graph-explorer__canvas">
                <GraphCanvas
                  key={graphState.data.snapshot_id}
                  snapshot={graphState.data}
                  colorMode={activeView}
                  allowDisclosureModeSwitch
                  focusNodeId={graphSource === 'job' ? focusedNodeId : null}
                  onActiveNodeChange={(node) => {
                    setActiveSkill(node?.kind === 'Skill' ? node : null)
                    if (node?.kind !== 'Skill') setFocusedNodeId(null)
                  }}
                  onDrillDownNode={handleNodeDrillDown}
                />
              </div>

              <details
                className="graph-explorer__legend"
                aria-label={activeView === 'technology' ? '技术栈图例' : '岗位级别图例'}
                open={legend.length <= 4}
              >
                <summary>
                  <span className="graph-explorer__legend-title">
                    {activeView === 'technology' ? '技术栈图例' : '岗位级别图例'}
                  </span>
                </summary>
                <div className="graph-explorer__legend-list">
                  {legend.length > 0
                    ? legend.map((item) => (
                      <span key={item.key} className="graph-explorer__legend-item">
                        <span className={`graph-explorer__legend-swatch graph-explorer__legend-swatch--${item.tokenIndex}`} aria-hidden="true" />
                        {item.label} <small>{item.count}</small>
                      </span>
                    ))
                    : <span className="graph-explorer__legend-empty">当前图谱没有可用于该维度的节点</span>}
                </div>
              </details>
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
