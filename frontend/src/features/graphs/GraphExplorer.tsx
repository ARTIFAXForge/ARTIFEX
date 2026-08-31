import { ThemedSelect } from '../../components/forms/ThemedSelect'
import {
  useEffect,
  useMemo,
  useState,
  type FormEvent,
} from 'react'
import { useResource } from '../../api/resource'
import { GraphApiErrorNotice } from './GraphApiErrorNotice'
import {
  ResourceEmpty,
  ResourceFeedback,
} from '../../components/workspace/ResourceWorkspace'
import { getOccupationFields } from '../fields/api'
import {
  getJobs,
  type JobSummary,
} from '../jobs/api'
import {
  getFieldGraph,
  getJobGraph,
} from './api'
import { GraphCanvas } from './GraphCanvas'
import { GraphJobPicker } from './GraphJobPicker'
import { jobTitle } from './jobLabels'
import {
  buildGraphAxisLegend,
  type GraphExplorerView,
} from './graphAxis'
import {
  applyGraphJobQuery,
  buildGraphJobsQuery,
  buildGraphSnapshotFromData,
  graphExplorerJobPageSize,
  readGraphJobQuery,
  selectDefaultField,
  type GraphExplorerQueryKind,
} from './graphExplorerLogic'
import { useDebouncedValue } from './useDebouncedValue'
import {
  buildGraphModel,
  readString,
  resolveNodeIdentifier,
  type GraphViewNode,
} from '../../components/graph/model'
import type { FieldGraphData, JobGraphData } from './types'
import './GraphExplorer.css'

/**
 * 关键词防抖窗口。低于这个值会在连续输入中间发出大量注定被丢弃的请求，
 * 高于它则会让「输入完了列表还没动」看起来像卡死。
 */
const jobQueryDebounceMs = 300

export type GraphExplorerProps = {
  graphField?: string | undefined
  graphJobId?: string | undefined
  onOpenOverview?: (() => void) | undefined
  onOpenField?: ((field: string) => void) | undefined
  onOpenJob?: ((jobId: string) => void) | undefined
  onManualQuery: (kind: GraphExplorerQueryKind, identifier: string) => void
  /**
   * GraphWorkbench 的 TopBar 已经渲染了跨层级的完整面包屑（快照 › 领域 › 岗位 ›
   * 技能）。再渲染这一条就是**第二个 navigation 地标**，读屏用户要在两条讲同一件
   * 事的路径里挑一条。外壳接管时关掉它。
   *
   * 关掉的只是那条路径本身：领域下拉是这一层唯一的换领域入口，TopBar 没有对应
   * 控件，所以它留在原地，只是不再包在 <nav> 里。
   */
  showBreadcrumb?: boolean | undefined
}

function currentRelativeHref(): string {
  return `${window.location.pathname}${window.location.search}${window.location.hash}`
}

export function GraphExplorer({
  graphField,
  graphJobId,
  onOpenOverview,
  onOpenField,
  onOpenJob,
  onManualQuery,
  showBreadcrumb = true,
}: GraphExplorerProps) {
  const [fallbackSource, setFallbackSource] =
    useState<GraphExplorerQueryKind>('field')
  const [fallbackFieldCode, setFallbackFieldCode] = useState('')
  const [fallbackJobId, setFallbackJobId] = useState('')
  const [selectedJob, setSelectedJob] = useState<JobSummary | null>(null)
  const [activeView, setActiveView] = useState<GraphExplorerView>('technology')
  const [activeSkill, setActiveSkill] = useState<GraphViewNode | null>(null)
  const [focusedNodeId, setFocusedNodeId] = useState<string | null>(null)
  const [manualIdentifier, setManualIdentifier] = useState('')
  const [manualError, setManualError] = useState('')

  const graphSource: GraphExplorerQueryKind = graphJobId
    ? 'job'
    : graphField
      ? 'field'
      : fallbackSource

  /*
   * 领域字典。以前每次进出下钻都要重新拉一遍（effect 依赖 graphField/graphJobId），
   * 现在交给查询层按 (workspaceId, key) 缓存：「领域 A → 岗位 → 退回领域 A」
   * 不再重放整条网络链路。
   */
  const fieldsQuery = useResource(
    ['graphs', 'explorer', 'fields'],
    ({ signal }) => getOccupationFields({ page: 1, pageSize: 100, signal }),
    { staleTime: 120_000 },
  )
  const fields = useMemo(
    () => fieldsQuery.data?.items ?? [],
    [fieldsQuery.data],
  )
  const fieldsFailed = fieldsQuery.status === 'error'

  /*
   * 默认领域是「派生值」而不是「effect 里回写的 state」：取数完成后再 setState
   * 会多跑一轮渲染，并且在缓存命中时那一轮根本不会发生，行为就分叉了。
   */
  const isFallbackRoute = !graphField && !graphJobId
  const resolvedFallbackFieldCode =
    isFallbackRoute && !fields.some((field) => field.code === fallbackFieldCode)
      ? selectDefaultField(fields)?.code ?? fallbackFieldCode
      : fallbackFieldCode
  const selectedFieldCode = graphField ?? resolvedFallbackFieldCode
  const selectedJobId = graphJobId ?? fallbackJobId

  const [jobListQuery, setJobListQuery] = useState(
    () => (typeof window === 'undefined'
      ? ''
      : readGraphJobQuery(window.location.search)),
  )
  const debouncedJobQuery = useDebouncedValue(
    jobListQuery.trim(),
    jobQueryDebounceMs,
  )
  const [jobPage, setJobPage] = useState(1)

  /*
   * 换关键词必须回到第一页，否则「第 3 页 + 新关键词」会直接落到一个空页上。
   * 用 React 官方的「渲染期按派生值调整 state」写法，避免 effect 里 setState。
   */
  const [pagedJobQuery, setPagedJobQuery] = useState(debouncedJobQuery)
  if (pagedJobQuery !== debouncedJobQuery) {
    setPagedJobQuery(debouncedJobQuery)
    setJobPage(1)
  }

  useEffect(() => {
    if (typeof window === 'undefined') return
    const current = currentRelativeHref()
    const next = applyGraphJobQuery(current, debouncedJobQuery)
    if (next === current) return
    // replaceState 而不是 pushState：逐字符输入不该在浏览器后退栈里堆出一串条目。
    window.history.replaceState(window.history.state, '', next)
  }, [debouncedJobQuery])

  const jobsEnabled = graphSource === 'field' && selectedFieldCode !== ''
  const jobsRequest = buildGraphJobsQuery({
    keyword: debouncedJobQuery,
    field: selectedFieldCode,
    level: '',
    page: jobPage,
    pageSize: graphExplorerJobPageSize,
  })
  const jobsQuery = useResource(
    [
      'graphs',
      'explorer',
      'jobs',
      selectedFieldCode,
      jobPage,
      debouncedJobQuery,
    ],
    ({ signal }) => getJobs({ ...jobsRequest, signal }),
    { enabled: jobsEnabled },
  )
  const jobsPage = jobsQuery.data ?? null
  const jobsFailed = jobsQuery.status === 'error'
  // 领域字典还没回来时同样算「岗位列表加载中」：那一刻连领域代码都没有，
  // 空着一块比写「当前领域没有岗位」诚实。
  const jobsLoading = graphSource === 'field' && (jobsEnabled
    ? jobsPage === null && !jobsFailed
    : fieldsQuery.data === undefined && !fieldsFailed)

  const graphIdentifier = graphSource === 'job'
    ? selectedJobId
    : selectedFieldCode
  const graphQuery = useResource<FieldGraphData | JobGraphData>(
    ['graphs', 'explorer', 'slice', graphSource, graphIdentifier],
    ({ signal }) => (graphSource === 'job'
      ? getJobGraph(graphIdentifier, signal)
      : getFieldGraph(graphIdentifier, signal)),
    // 实时切片的卖点就是「实时」：缓存只用来消除返回时的白屏，
    // staleTime 0 保证每次进入都会重新向 Neo4j 投影要一份。
    { enabled: graphIdentifier !== '', staleTime: 0 },
  )
  const graphSnapshot = useMemo(
    () => (graphQuery.data === undefined || graphIdentifier === ''
      ? null
      : buildGraphSnapshotFromData(
        graphSource,
        graphQuery.data,
        graphIdentifier,
      )),
    [graphIdentifier, graphQuery.data, graphSource],
  )
  const graphFailed = graphQuery.status === 'error'
  const graphLoading =
    graphIdentifier !== '' && graphSnapshot === null && !graphFailed

  const graphModel = useMemo(
    () => (graphSnapshot === null ? null : buildGraphModel(graphSnapshot)),
    [graphSnapshot],
  )
  const skillNodes = graphSource === 'job' && graphModel
    ? graphModel.nodes.filter((node) => node.kind === 'Skill')
    : []
  const legend = graphModel
    ? buildGraphAxisLegend(graphModel, activeView)
    : []
  const fieldRecord = graphModel?.nodes.find((node) => node.kind === 'Field')?.properties ?? null
  const jobRecord = graphModel?.nodes.find((node) => node.kind === 'Job')?.properties ?? null
  const resolvedFieldCode = selectedFieldCode
    || readString(fieldRecord, ['code', 'field_code'])
    || readString(jobRecord, ['field_code', 'field'])
    || ''
  const selectedField = fields.find((field) => field.code === resolvedFieldCode) ?? null
  const resolvedFieldName = selectedField?.display_name
    ?? readString(fieldRecord, ['display_name', 'name', 'field_name', 'label', 'code'])
    ?? resolvedFieldCode
  const resolvedJobName = selectedJob?.job_id === selectedJobId
    ? jobTitle(selectedJob)
    : readString(jobRecord, ['name', 'job_name'])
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
    setFallbackJobId(job.job_id)
    setSelectedJob(job)
    setFallbackSource('job')
  }

  function handleManualSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const identifier = manualIdentifier.trim()
    if (!identifier) {
      setManualError('请输入领域代码')
      return
    }
    setManualError('')
    onManualQuery('field', identifier)
  }

  function handleNodeDrillDown(node: GraphViewNode): boolean {
    const identifier = resolveNodeIdentifier(node)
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

  /**
   * 换领域的唯一入口。它长在面包屑里，但它不是路径的一段而是一个控件——
   * 所以外壳接管面包屑之后它要能单独活下来。
   */
  const fieldSelect = resolvedFieldCode ? (
    <ThemedSelect
      className="graphs-breadcrumb__field-select"
      aria-label={`选择图谱领域，当前为${resolvedFieldName}`}
      title={resolvedFieldCode}
      aria-current={
        showBreadcrumb && !selectedJobId && !activeSkill ? 'page' : undefined
      }
      value={resolvedFieldCode}
      disabled={fieldsQuery.status !== 'success' || fields.length === 0}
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
    </ThemedSelect>
  ) : null

  return (
    <div className="graph-explorer">
      {!showBreadcrumb && fieldSelect && (
        // 没有 <nav>：外壳的「图谱层级路径」是这一层唯一的导航地标。
        <div className="graphs-breadcrumb">{fieldSelect}</div>
      )}
      {showBreadcrumb && (
      <nav className="graphs-breadcrumb" aria-label="图谱下钻路径">
        <button type="button" onClick={onOpenOverview}>全景</button>
        {fieldSelect && (
          <>
            <span aria-hidden="true">›</span>
            {fieldSelect}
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
      )}

      <header className="graph-explorer__heading">
        <div>
          <span className="graph-explorer__eyebrow">Live graph slice</span>
          <h2 id="graph-explorer-heading">
            {graphSource === 'job' ? '实时岗位切片' : '实时领域切片'}
          </h2>
          <p>沿领域、岗位和技能逐层下钻，图谱轴与呈现方式在每一层保持可切换。</p>
        </div>
        {/* 这一页读的是实时 Neo4j 投影，不是任何一份冻结的快照；两者的数字随时
            可能对不上，界面上必须说清楚，否则用户会拿它当快照去做比对。 */}
        <p className="graph-explorer__live-badge" role="note">
          <span className="graph-explorer__live-dot" aria-hidden="true" />
          实时投影 · 非快照
          <small>数据直接来自当前图谱投影，随写入实时变化，不可用于版本比对。</small>
        </p>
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
              <GraphJobPicker
                query={jobListQuery}
                onQueryChange={setJobListQuery}
                appliedQuery={debouncedJobQuery}
                page={jobsPage}
                isLoading={jobsLoading}
                hasFailed={jobsFailed}
                error={jobsQuery.error}
                onRetry={() => { void jobsQuery.refetch() }}
                selectedJobId={selectedJobId}
                onSelectJob={handleJobSelect}
                onChangePage={setJobPage}
              />
            )}

            {graphSource === 'job' && (
              <div className="graph-explorer__source-content">
                <div className="graph-explorer__source-heading">
                  <span>技能点入口</span>
                  {graphSnapshot !== null && <small>{skillNodes.length} 项</small>}
                </div>
                {graphLoading && (
                  <ResourceFeedback tone="loading">正在读取技能节点……</ResourceFeedback>
                )}
                {graphSnapshot !== null && skillNodes.length === 0 && (
                  <ResourceEmpty
                    headingLevel={4}
                    title="当前岗位没有技能点"
                    description="图谱投影暂未返回可下钻的技能节点。"
                  />
                )}
                {skillNodes.length > 0 && (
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

            {fieldsFailed && (
              <GraphApiErrorNotice
                error={fieldsQuery.error}
                classifyOptions={{ resource: '领域' }}
                onRetry={() => { void fieldsQuery.refetch() }}
              />
            )}

            <details className="graph-explorer__advanced">
              <summary>按领域代码直达</summary>
              <form onSubmit={handleManualSubmit}>
                <label>
                  <span>领域代码</span>
                  <input
                    value={manualIdentifier}
                    placeholder="例如 artificial_intelligence"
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
            {graphSnapshot !== null && (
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
                {/*
                 * 这里给的是整片切片的分母。画布工具条上的「当前显示 …… ·
                 * 筛选隐藏 ……」才是筛选后的分子，两者合起来才是一组诚实的计数；
                 * 以前这行不带「切片共」三个字，读起来就像画布上正在显示的数量。
                 */}
                <span
                  className="graph-explorer__canvas-stats"
                  aria-live="polite"
                  title="画布筛选后的实时数量见画布工具条的「当前显示」。"
                >
                  切片共 {graphModel?.nodes.length.toLocaleString() ?? 0} 个节点 · {graphModel?.edges.length.toLocaleString() ?? 0} 条关系
                </span>
              </div>
            )}
          </header>

          {selectedFieldCode === '' && selectedJobId === '' && (
            <ResourceEmpty
              headingLevel={4}
              title="请选择图谱切片"
              description="从全景进入领域，或使用岗位直达入口。"
            />
          )}
          {graphLoading && (
            <ResourceFeedback tone="loading">正在读取实时图谱结构……</ResourceFeedback>
          )}
          {graphFailed && (
            <GraphApiErrorNotice
              error={graphQuery.error}
              classifyOptions={{
                resource: graphSource === 'job' ? '岗位图谱' : '领域图谱',
              }}
              onRetry={() => { void graphQuery.refetch() }}
            />
          )}
          {graphSnapshot !== null && (
            <div className="graph-explorer__canvas-frame">
              <div className="graph-explorer__canvas">
                <GraphCanvas
                  key={graphSnapshot.snapshot_id}
                  snapshot={graphSnapshot}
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
                  <span className="graph-explorer__legend-scope">切片全量</span>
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
                <p className="graph-explorer__legend-note">
                  计数按整片切片统计；画布筛选生效后的数量以工具条的「当前显示」为准。
                </p>
              </details>
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
