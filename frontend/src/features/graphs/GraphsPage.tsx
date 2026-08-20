import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type FormEvent,
  type ReactNode,
} from 'react'
import {
  Archive,
  Download,
  FolderOpen,
  GripVertical,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Search,
  X,
} from 'lucide-react'
import { ApiRequestError } from '../../api/client'
import {
  ResourceEmpty,
  ResourceFeedback,
  ResourcePageHeader,
} from '../../components/workspace/ResourceWorkspace'
import {
  createGraphSnapshot,
  getFieldGraph,
  getGraphSnapshotExport,
  getJobGraph,
} from './api'
import { GraphCanvas } from './GraphCanvas'
import {
  buildSnapshotComposition,
  snapshotTechnologyLimit,
  type SnapshotDistribution,
  type SnapshotDistributionItem,
} from './graphAxis'
import {
  getSnapshotDownloadFileName,
  serializeSnapshotExport,
} from './graphRequests'
import { GraphExplorer } from './GraphExplorer'
import {
  getJobs,
  type JobSummary,
} from '../jobs/api'
import type {
  CreateGraphSnapshotInput,
  FieldGraphData,
  GraphEvidenceEdge,
  GraphSnapshotBuildResult,
  GraphSnapshotExport,
  JobGraphData,
  JobSkillGraphEdge,
  JsonObject,
  JsonValue,
} from './types'
import './GraphsPage.css'

type GraphQueryKind = 'job' | 'field'

const graphPanelMinWidth = 320
const graphPanelDefaultWidth = 360
const graphCanvasMinWidth = 360
const graphSplitDividerWidth = 10

const isMockPreview = import.meta.env.VITE_ARTIFEX_PREVIEW_MODE === 'mock'
const recentSnapshotStoragePrefix = 'artifex.graphs.recent-snapshot'

function getRecentSnapshotStorageKey(workspaceId: string): string {
  return `${recentSnapshotStoragePrefix}:${workspaceId}`
}

function readRecentSnapshotId(workspaceId: string): string {
  try {
    return window.localStorage.getItem(getRecentSnapshotStorageKey(workspaceId))
      ?.trim() ?? ''
  } catch {
    return ''
  }
}

function rememberRecentSnapshotId(
  workspaceId: string,
  snapshotId: string,
): void {
  try {
    window.localStorage.setItem(
      getRecentSnapshotStorageKey(workspaceId),
      snapshotId,
    )
  } catch {
    // 本地便捷记录不可用时，指定快照路由仍然是可恢复的事实来源。
  }
}

type GraphQueryState =
  | { status: 'idle' }
  | { status: 'loading' }
  | {
      status: 'success'
      identifier: string
      result:
        | { kind: 'job'; data: JobGraphData }
        | { kind: 'field'; data: FieldGraphData }
    }
  | { status: 'error'; message: string }

type SnapshotBuildState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; data: GraphSnapshotBuildResult }
  | { status: 'error'; message: string }

type SnapshotExportState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; data: GraphSnapshotExport }
  | { status: 'error'; message: string }

type JobDirectState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'success'; items: JobSummary[] }
  | { status: 'error'; message: string }

const recordTitleKeys = [
  'name',
  'display_name',
  'job_name',
  'skill_name',
  'code',
  'job_id',
  'skill_id',
  'evidence_id',
  'source_id',
] as const

const recordIdentifierKeys = [
  'job_id',
  'skill_id',
  'evidence_id',
  'source_id',
  'code',
  'edge_id',
] as const

function getErrorMessage(error: unknown, resource: string): string {
  if (error instanceof ApiRequestError) {
    return `${error.message}（${error.code}）`
  }

  if (error instanceof TypeError) {
    return `无法连接${resource}服务，请确认后端服务已启动`
  }

  if (error instanceof Error) {
    return error.message
  }

  return `加载${resource}时发生未知错误`
}

function getScalarText(value: JsonValue | undefined): string | null {
  if (
    typeof value === 'string' ||
    typeof value === 'number' ||
    typeof value === 'boolean'
  ) {
    return String(value)
  }

  return null
}

function getRecordValue(
  record: JsonObject,
  keys: readonly string[],
): string | null {
  for (const key of keys) {
    const value = getScalarText(record[key])

    if (value) {
      return value
    }
  }

  return null
}

function getRecordTitle(
  record: JsonObject,
  fallback: string,
): string {
  return getRecordValue(record, recordTitleKeys) ?? fallback
}

function getRecordIdentifier(record: JsonObject): string | null {
  return getRecordValue(record, recordIdentifierKeys)
}

function getRelationshipSummary(
  relationship: JsonObject,
): string {
  const relationType = getRecordValue(relationship, [
    'type',
    'rel_type',
  ])
  const weight = getScalarText(relationship.weight)
  const confidence = getScalarText(relationship.confidence)

  return [
    relationType,
    weight ? `权重 ${weight}` : null,
    confidence ? `置信度 ${confidence}` : null,
  ]
    .filter((item): item is string => item !== null)
    .join(' · ') || '关系详情见结构数据'
}

function formatDateTime(value: string): string {
  const date = new Date(value)

  if (Number.isNaN(date.getTime())) {
    return value
  }

  return new Intl.DateTimeFormat('zh-CN', {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

function JsonDetails({
  label,
  value,
}: {
  label: string
  value: JsonValue | JsonObject
}) {
  return (
    <details className="graph-json-details">
      <summary>{label}</summary>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </details>
  )
}

function RecordSummary({
  title,
  record,
}: {
  title: string
  record: JsonObject
}) {
  const scalarEntries = Object.entries(record)
    .map(([key, value]) => [key, getScalarText(value)] as const)
    .filter((entry): entry is readonly [string, string] => entry[1] !== null)
    .slice(0, 8)

  return (
    <section className="graph-record-summary">
      <h4>{title}</h4>
      {scalarEntries.length > 0 && (
        <dl>
          {scalarEntries.map(([key, value]) => (
            <div key={key}>
              <dt>{key}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      )}
      <JsonDetails label="查看原始结构" value={record} />
    </section>
  )
}

function SkillEdgeList({
  edges,
}: {
  edges: JobSkillGraphEdge[]
}) {
  if (edges.length === 0) {
    return <p className="graph-section-empty">暂无技能关系。</p>
  }

  return (
    <ul className="graph-structure-list">
      {edges.map((edge, index) => {
        const identifier = getRecordIdentifier(edge.skill)

        return (
          <li key={identifier ?? `skill-edge-${index}`}>
            <div className="graph-structure-list__heading">
              <div>
                <strong>
                  {getRecordTitle(edge.skill, `技能 ${index + 1}`)}
                </strong>
                {identifier && <code>{identifier}</code>}
              </div>
              <span>{getRelationshipSummary(edge.relationship)}</span>
            </div>
            <div className="graph-structure-list__details">
              <JsonDetails label="技能属性" value={edge.skill} />
              <JsonDetails label="关系属性" value={edge.relationship} />
            </div>
          </li>
        )
      })}
    </ul>
  )
}

function EvidenceList({
  evidences,
}: {
  evidences: GraphEvidenceEdge[]
}) {
  if (evidences.length === 0) {
    return <p className="graph-section-empty">暂无证据关系。</p>
  }

  return (
    <ul className="graph-structure-list">
      {evidences.map((edge, index) => {
        const evidenceId = getRecordIdentifier(edge.evidence)
        const sourceName = edge.source
          ? getRecordTitle(edge.source, '来源记录')
          : '未关联来源'

        return (
          <li key={evidenceId ?? `evidence-edge-${index}`}>
            <div className="graph-structure-list__heading">
              <div>
                <strong>
                  {getRecordTitle(edge.evidence, `证据 ${index + 1}`)}
                </strong>
                {evidenceId && <code>{evidenceId}</code>}
              </div>
              <span>{sourceName}</span>
            </div>
            <div className="graph-structure-list__details">
              <JsonDetails label="证据属性" value={edge.evidence} />
              {edge.source && (
                <JsonDetails label="来源属性" value={edge.source} />
              )}
            </div>
          </li>
        )
      })}
    </ul>
  )
}

function JobGraphResult({ data }: { data: JobGraphData }) {
  return (
    <div className="graph-result-sections">
      <div className="graph-result-summary-grid">
        <RecordSummary title="岗位" record={data.job} />
        {data.field ? (
          <RecordSummary title="所属领域" record={data.field} />
        ) : (
          <section className="graph-record-summary">
            <h4>所属领域</h4>
            <p>当前图谱没有返回领域节点。</p>
          </section>
        )}
      </div>

      <section className="graph-result-section">
        <header>
          <h4>技能关系</h4>
          <span>{data.skills.length} 条</span>
        </header>
        <SkillEdgeList edges={data.skills} />
      </section>

      <section className="graph-result-section">
        <header>
          <h4>证据与来源</h4>
          <span>{data.evidences.length} 条</span>
        </header>
        <EvidenceList evidences={data.evidences} />
      </section>
    </div>
  )
}

function FieldGraphResult({ data }: { data: FieldGraphData }) {
  const evidenceGroups = Object.entries(data.evidences_by_job)

  return (
    <div className="graph-result-sections">
      <RecordSummary title="领域" record={data.field} />

      <section className="graph-result-section">
        <header>
          <h4>岗位节点</h4>
          <span>{data.jobs.length} 个</span>
        </header>
        {data.jobs.length === 0 ? (
          <p className="graph-section-empty">暂无岗位节点。</p>
        ) : (
          <ul className="graph-structure-list graph-structure-list--compact">
            {data.jobs.map((job, index) => {
              const jobId = getRecordIdentifier(job)

              return (
                <li key={jobId ?? `field-job-${index}`}>
                  <div className="graph-structure-list__heading">
                    <div>
                      <strong>
                        {getRecordTitle(job, `岗位 ${index + 1}`)}
                      </strong>
                      {jobId && <code>{jobId}</code>}
                    </div>
                  </div>
                  <JsonDetails label="岗位属性" value={job} />
                </li>
              )
            })}
          </ul>
        )}
      </section>

      <section className="graph-result-section">
        <header>
          <h4>岗位技能关系</h4>
          <span>{data.skill_edges.length} 条</span>
        </header>
        <SkillEdgeList edges={data.skill_edges} />
      </section>

      <section className="graph-result-section">
        <header>
          <h4>按岗位归集的证据</h4>
          <span>{evidenceGroups.length} 组</span>
        </header>
        {evidenceGroups.length === 0 ? (
          <p className="graph-section-empty">暂无岗位证据关系。</p>
        ) : (
          <div className="graph-evidence-groups">
            {evidenceGroups.map(([jobId, evidences]) => (
              <details key={jobId}>
                <summary>
                  <span>{jobId}</span>
                  <small>{evidences.length} 条证据</small>
                </summary>
                <EvidenceList evidences={evidences} />
              </details>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}

type SnapshotDistributionPanelProps = {
  id: string
  title: string
  distribution: SnapshotDistribution
  unit: string
  colorMode?: 'axis' | 'node'
  onItemClick?: (item: SnapshotDistributionItem) => void
  isItemInteractive?: (item: SnapshotDistributionItem) => boolean
}

function snapshotDistributionColorClass(
  item: SnapshotDistributionItem,
  colorMode: SnapshotDistributionPanelProps['colorMode'],
): string {
  return colorMode === 'node'
    ? `is-kind-${item.key.toLowerCase()}`
    : `is-axis-${item.tokenIndex}`
}

function SnapshotDistributionPanel({
  id,
  title,
  distribution,
  unit,
  colorMode = 'axis',
  onItemClick,
  isItemInteractive,
}: SnapshotDistributionPanelProps) {
  const accessibleDistribution = distribution.items.length > 0
    ? distribution.items
      .map((item) => `${item.label} ${item.count}`)
      .join('，')
    : `当前快照没有${title}数据`

  return (
    <section
      className="graphs-snapshot-distribution"
      aria-labelledby={id}
    >
      <header>
        <h4 id={id}>{title}</h4>
        <span>
          共 <strong>{distribution.total.toLocaleString('zh-CN')}</strong> {unit}，
          {distribution.distinctCount} 类
        </span>
      </header>
      <div
        className="graphs-snapshot-distribution__band"
        role="img"
        aria-label={accessibleDistribution}
      >
        {distribution.items.map((item) => (
          <span
            key={item.key}
            className={`graphs-snapshot-distribution__segment ${snapshotDistributionColorClass(item, colorMode)}`}
            style={{ flexGrow: item.share }}
            aria-hidden="true"
          />
        ))}
      </div>
      {distribution.items.length > 0 ? (
        <ul className="graphs-snapshot-distribution__legend">
          {distribution.items.map((item) => (
            <li key={item.key}>
              <span
                className={`graphs-snapshot-distribution__swatch ${snapshotDistributionColorClass(item, colorMode)}`}
                aria-hidden="true"
              />
              {onItemClick && isItemInteractive?.(item) ? (
                <button
                  type="button"
                  title={item.label}
                  onClick={() => onItemClick(item)}
                >
                  {item.label}
                </button>
              ) : (
                <span title={item.label}>{item.label}</span>
              )}
              <strong>{item.count.toLocaleString('zh-CN')}</strong>
            </li>
          ))}
        </ul>
      ) : (
        <p className="graph-section-empty">当前快照暂无可统计数据。</p>
      )}
    </section>
  )
}

function SnapshotCompositionOverview({
  snapshot,
  onOpenField,
}: {
  snapshot: GraphSnapshotExport
  onOpenField?: (field: string) => void
}) {
  const [isFieldDirectoryOpen, setIsFieldDirectoryOpen] = useState(false)
  const composition = useMemo(
    () => buildSnapshotComposition(snapshot),
    [snapshot],
  )
  const fields = useMemo(() => (
    snapshot.nodes
      .filter((node) => node.labels.includes('Field'))
      .flatMap((node) => {
        const code = getScalarText(node.properties.code)
        if (!code) return []
        return [{
          code,
          label: getScalarText(node.properties.display_name)
            ?? getScalarText(node.properties.name)
            ?? code,
        }]
      })
      .sort((left, right) => left.label.localeCompare(right.label, 'zh-CN'))
  ), [snapshot.nodes])

  return (
    <section
      className="graphs-snapshot-composition"
      aria-labelledby="graphs-snapshot-composition-title"
    >
      <header className="graphs-snapshot-composition__heading">
        <div>
          <h3 id="graphs-snapshot-composition-title">构成概览</h3>
          <p>统计来自完整快照，打开后默认进入星云全景，也可切换逐层展开。</p>
        </div>
        <p className="graphs-snapshot-composition__total">
          <strong>{composition.nodeTypes.total.toLocaleString('zh-CN')}</strong> 个节点
          <span aria-hidden="true"> / </span>
          <strong>{composition.relationTypes.total.toLocaleString('zh-CN')}</strong> 条关系
        </p>
      </header>
      <div className="graphs-snapshot-composition__grid">
        <SnapshotDistributionPanel
          id="graphs-snapshot-node-types"
          title="节点类型"
          distribution={composition.nodeTypes}
          unit="个节点"
          colorMode="node"
          isItemInteractive={(item) => item.key === 'Field'}
          onItemClick={(item) => {
            if (item.key === 'Field') setIsFieldDirectoryOpen(true)
          }}
        />
        <SnapshotDistributionPanel
          id="graphs-snapshot-technologies"
          title={`技术栈 Top ${snapshotTechnologyLimit}`}
          distribution={composition.technologies}
          unit="个技能"
        />
        <SnapshotDistributionPanel
          id="graphs-snapshot-job-levels"
          title="岗位层级"
          distribution={composition.jobLevels}
          unit="个岗位"
        />
        <SnapshotDistributionPanel
          id="graphs-snapshot-relation-types"
          title="关系类型"
          distribution={composition.relationTypes}
          unit="条关系"
        />
      </div>
      {fields.length > 0 && (
        <details
          className="graphs-field-directory"
          open={isFieldDirectoryOpen}
          onToggle={(event) => setIsFieldDirectoryOpen(event.currentTarget.open)}
        >
          <summary>领域下钻 <span>{fields.length} 个领域</span></summary>
          <ul>
            {fields.map((field) => (
              <li key={field.code}>
                <button
                  type="button"
                  onClick={() => onOpenField?.(field.code)}
                >
                  <strong>{field.label}</strong>
                  <code>{field.code}</code>
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}

type GraphsDialogProps = {
  open: boolean
  className: string
  labelledBy: string
  describedBy?: string
  onRequestClose: () => void
  onAfterClose?: () => void
  initialFocusRef?: { current: HTMLElement | null }
  children: ReactNode
}

function GraphsDialog({
  open,
  className,
  labelledBy,
  describedBy,
  onRequestClose,
  onAfterClose,
  initialFocusRef,
  children,
}: GraphsDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const backdropPressRef = useRef(false)
  const returnFocusRef = useRef<HTMLElement | null>(null)

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return

    if (open && !dialog.open) {
      returnFocusRef.current = document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null
      dialog.showModal()
      initialFocusRef?.current?.focus()
    } else if (!open && dialog.open) {
      dialog.close()
    }
  }, [initialFocusRef, open])

  useEffect(() => () => {
    const dialog = dialogRef.current
    if (dialog?.open) dialog.close()
  }, [])

  function restoreFocus() {
    const target = returnFocusRef.current
    returnFocusRef.current = null
    if (target?.isConnected) target.focus()
  }

  return (
    <dialog
      className={className}
      ref={dialogRef}
      aria-labelledby={labelledBy}
      aria-describedby={describedBy}
      onCancel={(event) => {
        event.preventDefault()
        onRequestClose()
      }}
      onClose={() => {
        onRequestClose()
        restoreFocus()
        onAfterClose?.()
      }}
      onPointerDown={(event) => {
        backdropPressRef.current = event.target === dialogRef.current
      }}
      onClick={(event) => {
        if (
          backdropPressRef.current
          && event.target === dialogRef.current
        ) {
          onRequestClose()
        }
        backdropPressRef.current = false
      }}
    >
      {children}
    </dialog>
  )
}

export type GraphsPageProps = {
  /**
   * Mirrors the server's knowledge.rebuild guard on POST /graphs/snapshots.
   * Reading and exporting a snapshot only needs catalog.read, so those stay
   * available to every role.
   */
  canRebuild?: boolean
  workspaceId?: string
  snapshotId?: string
  graphField?: string
  graphJobId?: string
  onOpenOverview?: () => void
  onOpenSnapshot?: (snapshotId: string) => void
  onOpenField?: (field: string) => void
  onOpenJob?: (jobId: string) => void
}

export function GraphsPage({
  canRebuild = true,
  workspaceId = 'current',
  snapshotId,
  graphField,
  graphJobId,
  onOpenOverview,
  onOpenSnapshot,
  onOpenField,
  onOpenJob,
}: GraphsPageProps = {}) {
  const isSnapshotView = !graphField && !graphJobId
  const [isQueryResultOpen, setIsQueryResultOpen] = useState(false)
  const [isCreateSnapshotOpen, setIsCreateSnapshotOpen] = useState(false)
  const [isOpenSnapshotOpen, setIsOpenSnapshotOpen] = useState(false)
  const [isJobDirectOpen, setIsJobDirectOpen] = useState(false)
  const [isGraphViewerOpen, setIsGraphViewerOpen] = useState(false)
  const [isGraphPanelVisible, setIsGraphPanelVisible] = useState(true)
  const [graphPanelWidth, setGraphPanelWidth] = useState(
    graphPanelDefaultWidth,
  )
  const [graphPanelAriaMaxWidth, setGraphPanelAriaMaxWidth] = useState(
    graphPanelDefaultWidth,
  )
  const [isCanvasCollapsed, setIsCanvasCollapsed] = useState(false)
  const [isResizingGraphPanel, setIsResizingGraphPanel] = useState(false)
  const createSnapshotInputRef = useRef<HTMLInputElement>(null)
  const openSnapshotInputRef = useRef<HTMLInputElement>(null)
  const jobDirectInputRef = useRef<HTMLInputElement>(null)
  const graphViewerTitleRef = useRef<HTMLHeadingElement>(null)
  const graphViewerReturnFocusRef = useRef<HTMLElement | null>(null)
  const snapshotOverviewRef = useRef<HTMLElement>(null)
  const graphSplitRef = useRef<HTMLDivElement>(null)
  const [queryState, setQueryState] = useState<GraphQueryState>({
    status: 'idle',
  })
  const [snapshotLabel, setSnapshotLabel] = useState('')
  const [rebuildBeforeSnapshot, setRebuildBeforeSnapshot] =
    useState(false)
  const [pendingSnapshot, setPendingSnapshot] =
    useState<CreateGraphSnapshotInput | null>(null)
  const [snapshotBuildState, setSnapshotBuildState] =
    useState<SnapshotBuildState>({ status: 'idle' })
  const [snapshotIdInput, setSnapshotIdInput] = useState('')
  const [snapshotExportState, setSnapshotExportState] =
    useState<SnapshotExportState>({ status: 'idle' })
  const [jobDirectQuery, setJobDirectQuery] = useState('')
  const [jobDirectState, setJobDirectState] = useState<JobDirectState>({
    status: 'idle',
  })
  const graphControllerRef = useRef<AbortController | null>(null)
  const snapshotControllerRef = useRef<AbortController | null>(null)
  const exportControllerRef = useRef<AbortController | null>(null)
  const jobDirectControllerRef = useRef<AbortController | null>(null)

  const toggleGraphCanvasVisibility = useCallback(() => {
    if (!isCanvasCollapsed) {
      setIsCanvasCollapsed(true)
      return
    }

    const splitWidth = graphSplitRef.current?.getBoundingClientRect().width ?? 0
    const needsSinglePane = splitWidth > 0
      && splitWidth < graphPanelWidth + graphSplitDividerWidth + graphCanvasMinWidth
    if (needsSinglePane) setIsGraphPanelVisible(false)
    setIsCanvasCollapsed(false)
  }, [graphPanelWidth, isCanvasCollapsed])

  useEffect(() => {
    return () => {
      graphControllerRef.current?.abort()
      snapshotControllerRef.current?.abort()
      exportControllerRef.current?.abort()
      jobDirectControllerRef.current?.abort()
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    exportControllerRef.current?.abort()
    exportControllerRef.current = controller
    const targetSnapshotId = isSnapshotView
      ? snapshotId ?? readRecentSnapshotId(workspaceId)
      : ''

    void Promise.resolve().then(() => {
      if (controller.signal.aborted) return
      setIsGraphViewerOpen(false)
      setIsGraphPanelVisible(true)
      setIsCanvasCollapsed(false)
      graphViewerReturnFocusRef.current = null
      if (!targetSnapshotId) {
        setSnapshotExportState({ status: 'idle' })
        return
      }
      setSnapshotIdInput(targetSnapshotId)
      setSnapshotExportState({ status: 'loading' })
    })

    if (!targetSnapshotId) return () => controller.abort()

    void getGraphSnapshotExport(targetSnapshotId, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return
        rememberRecentSnapshotId(workspaceId, data.snapshot_id)
        setSnapshotExportState({ status: 'success', data })
        setIsGraphViewerOpen(true)
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setSnapshotExportState({
          status: 'error',
          message: getErrorMessage(error, '快照导出'),
        })
      })

    return () => controller.abort()
  }, [isSnapshotView, snapshotId, workspaceId])

  const closeGraphViewer = useCallback(() => {
    setIsGraphViewerOpen(false)
    setIsGraphPanelVisible(true)
    setIsCanvasCollapsed(false)
    setIsResizingGraphPanel(false)
    const returnTarget = graphViewerReturnFocusRef.current
    graphViewerReturnFocusRef.current = null
    if (returnTarget?.isConnected) {
      window.setTimeout(() => returnTarget.focus(), 0)
    }
  }, [])

  useEffect(() => {
    if (!isGraphViewerOpen) return

    // 快照落地页仍在分栏左侧；在它已挂载后记录返回点，关闭/面包屑均回到同一处。
    graphViewerReturnFocusRef.current ??= snapshotOverviewRef.current

    const focusTarget = window.setTimeout(() => {
      graphViewerTitleRef.current?.focus()
    }, 0)

    function toggleGraphWorkspaceShortcut(event: KeyboardEvent) {
      const target = event.target
      const isEditingText = target instanceof HTMLElement
        && Boolean(target.closest('input, textarea, select, [contenteditable="true"]'))

      if (isEditingText) return

      if (event.key === 'Escape' && !event.defaultPrevented) {
        // 原生 modal 的 cancel 会发生在 keydown 后；焦点仍在对话框内时让它先
        // 独占 Esc，避免关闭岗位直达、创建/切换快照时顺带退出沉浸图谱。
        const activeElement = document.activeElement
        if (
          activeElement instanceof HTMLElement
          && activeElement.closest('dialog[open]')
        ) return
        event.preventDefault()
        closeGraphViewer()
      } else if (event.ctrlKey && event.altKey && event.key.toLowerCase() === 'b') {
        event.preventDefault()
        setIsGraphPanelVisible((visible) => !visible)
      } else if (event.ctrlKey && event.altKey && event.key.toLowerCase() === 'g') {
        event.preventDefault()
        toggleGraphCanvasVisibility()
      }
    }

    window.addEventListener('keydown', toggleGraphWorkspaceShortcut)
    return () => {
      window.clearTimeout(focusTarget)
      window.removeEventListener('keydown', toggleGraphWorkspaceShortcut)
    }
  }, [closeGraphViewer, isGraphViewerOpen, toggleGraphCanvasVisibility])

  function getGraphSplitWidth() {
    return graphSplitRef.current?.getBoundingClientRect().width ?? 0
  }

  function getGraphPanelExpandedMaxWidth() {
    return Math.floor(
      getGraphSplitWidth() - graphSplitDividerWidth - graphCanvasMinWidth,
    )
  }

  function getGraphPanelCollapsedMaxWidth() {
    return Math.floor(getGraphSplitWidth() - graphSplitDividerWidth)
  }

  function setGraphPanelWidthWithinBounds(nextWidth: number) {
    const expandedMaxWidth = getGraphPanelExpandedMaxWidth()
    const collapsedMaxWidth = getGraphPanelCollapsedMaxWidth()

    if (nextWidth > expandedMaxWidth) {
      setIsCanvasCollapsed(true)
      setGraphPanelWidth(Math.min(
        Math.max(graphPanelMinWidth, collapsedMaxWidth),
        Math.max(graphPanelMinWidth, Math.round(nextWidth)),
      ))
      return
    }

    setIsCanvasCollapsed(false)
    setGraphPanelWidth(Math.max(
      graphPanelMinWidth,
      Math.min(expandedMaxWidth, Math.round(nextWidth)),
    ))
  }

  function adjustGraphPanelWidth(delta: number) {
    setGraphPanelWidthWithinBounds(graphPanelWidth + delta)
  }

  useEffect(() => {
    if (!isGraphViewerOpen) return

    const split = graphSplitRef.current
    if (!split) return

    function updateGraphPanelAriaMaxWidth() {
      const width = split?.getBoundingClientRect().width ?? 0
      const expandedMaxWidth = width
        - graphSplitDividerWidth
        - graphCanvasMinWidth
      const collapsedMaxWidth = width - graphSplitDividerWidth

      if (
        width > 0
        && isGraphPanelVisible
        && !isCanvasCollapsed
        && graphPanelWidth > expandedMaxWidth
      ) {
        setIsCanvasCollapsed(true)
        setGraphPanelWidth((currentWidth) => Math.min(
          Math.max(graphPanelMinWidth, collapsedMaxWidth),
          Math.max(graphPanelMinWidth, currentWidth),
        ))
      }

      const maxWidth = isCanvasCollapsed
        ? collapsedMaxWidth
        : expandedMaxWidth
      setGraphPanelAriaMaxWidth(Math.max(graphPanelMinWidth, Math.floor(maxWidth)))
    }

    updateGraphPanelAriaMaxWidth()
    const resizeObserver = typeof ResizeObserver === 'undefined'
      ? null
      : new ResizeObserver(updateGraphPanelAriaMaxWidth)
    resizeObserver?.observe(split)

    return () => resizeObserver?.disconnect()
  }, [graphPanelWidth, isCanvasCollapsed, isGraphPanelVisible, isGraphViewerOpen])

  useEffect(() => {
    if (!isResizingGraphPanel) return

    function handlePointerMove(event: PointerEvent) {
      const split = graphSplitRef.current
      if (!split) return

      const rect = split.getBoundingClientRect()
      const requestedWidth = Math.floor(event.clientX - rect.left)
      const expandedMaxWidth = Math.floor(
        rect.width - graphSplitDividerWidth - graphCanvasMinWidth,
      )
      const collapsedMaxWidth = Math.floor(
        rect.width - graphSplitDividerWidth,
      )

      if (requestedWidth > expandedMaxWidth) {
        setIsCanvasCollapsed(true)
        setGraphPanelWidth(Math.min(
          Math.max(graphPanelMinWidth, collapsedMaxWidth),
          Math.max(graphPanelMinWidth, requestedWidth),
        ))
        return
      }

      setIsCanvasCollapsed(false)
      setGraphPanelWidth(Math.max(
        graphPanelMinWidth,
        Math.min(expandedMaxWidth, requestedWidth),
      ))
    }

    function stopResizing() {
      setIsResizingGraphPanel(false)
    }

    window.addEventListener('pointermove', handlePointerMove)
    window.addEventListener('pointerup', stopResizing)
    window.addEventListener('pointercancel', stopResizing)
    return () => {
      window.removeEventListener('pointermove', handlePointerMove)
      window.removeEventListener('pointerup', stopResizing)
      window.removeEventListener('pointercancel', stopResizing)
    }
  }, [isResizingGraphPanel])

  async function runGraphQuery(
    kind: GraphQueryKind,
    rawIdentifier: string,
  ) {
    const identifier = rawIdentifier.trim()

    if (!identifier) {
      setQueryState({
        status: 'error',
        message: kind === 'job' ? '请输入岗位 ID' : '请输入领域代码',
      })
      return
    }

    graphControllerRef.current?.abort()
    const controller = new AbortController()
    graphControllerRef.current = controller
    setQueryState({ status: 'loading' })

    try {
      const result =
        kind === 'job'
          ? {
              kind: 'job' as const,
              data: await getJobGraph(identifier, controller.signal),
            }
          : {
              kind: 'field' as const,
              data: await getFieldGraph(identifier, controller.signal),
            }

      if (!controller.signal.aborted) {
        setQueryState({
          status: 'success',
          identifier,
          result,
        })
        setIsQueryResultOpen(true)
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setQueryState({
          status: 'error',
          message: getErrorMessage(error, '图谱查询'),
        })
      }
    }
  }

  function handleAdvancedGraphQuery(
    kind: GraphQueryKind,
    identifier: string,
  ) {
    if (kind === 'field' && onOpenField) {
      onOpenField(identifier)
      return
    }
    if (kind === 'job' && onOpenJob) {
      onOpenJob(identifier)
      return
    }
    void runGraphQuery(kind, identifier)
  }

  function closeJobDirect() {
    jobDirectControllerRef.current?.abort()
    setIsJobDirectOpen(false)
  }

  function openJobDirect() {
    setJobDirectState({ status: 'idle' })
    setIsJobDirectOpen(true)
  }

  function navigateToJob(jobId: string) {
    const normalizedJobId = jobId.trim()
    if (!normalizedJobId) {
      setJobDirectState({ status: 'error', message: '请输入岗位名称或岗位 ID' })
      return
    }
    closeJobDirect()
    handleAdvancedGraphQuery('job', normalizedJobId)
  }

  async function handleJobDirectSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const keyword = jobDirectQuery.trim()
    if (!keyword) {
      setJobDirectState({ status: 'error', message: '请输入岗位名称或岗位 ID' })
      return
    }

    jobDirectControllerRef.current?.abort()
    const controller = new AbortController()
    jobDirectControllerRef.current = controller
    setJobDirectState({ status: 'loading' })

    try {
      const page = await getJobs({
        page: 1,
        pageSize: 20,
        keyword,
        signal: controller.signal,
      })
      if (!controller.signal.aborted) {
        setJobDirectState({ status: 'success', items: page.items })
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setJobDirectState({
          status: 'error',
          message: getErrorMessage(error, '岗位搜索'),
        })
      }
    }
  }

  async function runSnapshotBuild(input: CreateGraphSnapshotInput) {
    snapshotControllerRef.current?.abort()
    const controller = new AbortController()
    snapshotControllerRef.current = controller
    setPendingSnapshot(null)
    setSnapshotExportState({ status: 'idle' })
    setIsGraphViewerOpen(false)
    setSnapshotBuildState({ status: 'loading' })

    try {
      const data = await createGraphSnapshot(input, controller.signal)

      if (!controller.signal.aborted) {
        setSnapshotBuildState({ status: 'success', data })
        setSnapshotIdInput(data.snapshot_id)
        setIsCreateSnapshotOpen(false)
        rememberRecentSnapshotId(workspaceId, data.snapshot_id)
        if (onOpenSnapshot) {
          onOpenSnapshot(data.snapshot_id)
        } else {
          void loadSnapshotExport(data.snapshot_id)
        }
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setSnapshotBuildState({
          status: 'error',
          message: getErrorMessage(error, '图谱快照'),
        })
      }
    }
  }

  function handleSnapshotSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const input: CreateGraphSnapshotInput = {
      rebuild: rebuildBeforeSnapshot,
      label: snapshotLabel.trim() || null,
    }

    if (input.rebuild) {
      setPendingSnapshot(input)
      return
    }

    void runSnapshotBuild(input)
  }

  async function loadSnapshotExport(snapshotId: string) {
    const normalizedSnapshotId = snapshotId.trim()

    if (!normalizedSnapshotId) {
      setSnapshotExportState({
        status: 'error',
        message: '请输入快照 ID',
      })
      return
    }

    if (onOpenSnapshot) {
      setIsOpenSnapshotOpen(false)
      onOpenSnapshot(normalizedSnapshotId)
      return
    }

    exportControllerRef.current?.abort()
    const controller = new AbortController()
    exportControllerRef.current = controller
    setIsGraphViewerOpen(false)
    setIsCanvasCollapsed(false)
    setIsResizingGraphPanel(false)
    graphViewerReturnFocusRef.current = null
    setSnapshotExportState({ status: 'loading' })

    try {
      const data = await getGraphSnapshotExport(
        normalizedSnapshotId,
        controller.signal,
      )

      if (!controller.signal.aborted) {
        rememberRecentSnapshotId(workspaceId, data.snapshot_id)
        setSnapshotExportState({ status: 'success', data })
        setIsOpenSnapshotOpen(false)
        setIsGraphViewerOpen(true)
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) {
        setSnapshotExportState({
          status: 'error',
          message: getErrorMessage(error, '快照导出'),
        })
      }
    }
  }

  function handleSnapshotExportSubmit(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()
    void loadSnapshotExport(snapshotIdInput)
  }

  function downloadSnapshot(snapshot: GraphSnapshotExport) {
    const blob = new Blob([serializeSnapshotExport(snapshot)], {
      type: 'application/json;charset=utf-8',
    })
    const downloadUrl = URL.createObjectURL(blob)
    const anchor = document.createElement('a')

    anchor.href = downloadUrl
    anchor.download = getSnapshotDownloadFileName(snapshot.snapshot_id)
    document.body.append(anchor)
    anchor.click()
    anchor.remove()
    window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1_000)
  }

  return (
    <section className="resource-page graphs-page" aria-labelledby="graphs-heading">
      <div
        ref={graphSplitRef}
        className={`graphs-split graphs-immersive-workspace${isSnapshotView ? ' has-context' : ' is-drilldown'}${isSnapshotView && isGraphViewerOpen && snapshotExportState.status === 'success' ? ' is-canvas-open' : ''}${!isGraphPanelVisible ? ' is-panel-hidden' : ''}${isCanvasCollapsed ? ' is-canvas-collapsed' : ''}${isResizingGraphPanel ? ' is-resizing' : ''}`}
        style={{ '--graphs-panel-width': `${graphPanelWidth}px` } as CSSProperties}
        aria-label="能力图谱工作区"
        role="region"
      >
        {isSnapshotView && (
          <div className="graphs-context-bar">
              <nav className="graphs-breadcrumb" aria-label="图谱下钻路径">
                <button type="button" aria-current="page" onClick={onOpenOverview}>
                  全景
                </button>
              </nav>

              {snapshotExportState.status === 'success' && (
                <div className="graphs-snapshot-source" aria-label="全景数据来源">
                  <div className="graphs-snapshot-source__line">
                    <p>
                      数据来自{' '}
                      <code title={snapshotExportState.data.snapshot_id}>
                        {snapshotExportState.data.snapshot_id.length > 17
                          ? snapshotExportState.data.snapshot_id.slice(0, 17)
                          : snapshotExportState.data.snapshot_id}
                      </code>
                      <span aria-hidden="true"> · </span>
                      {formatDateTime(snapshotExportState.data.created_at)}
                    </p>
                    <div className="graphs-snapshot-actions" aria-label="全景操作">
                      <button type="button" onClick={openJobDirect}>
                        <Search size={13} aria-hidden="true" /> 岗位直达
                      </button>
                      {canRebuild && (
                        <button
                          type="button"
                          onClick={() => {
                            setPendingSnapshot(null)
                            if (snapshotBuildState.status === 'error') {
                              setSnapshotBuildState({ status: 'idle' })
                            }
                            setIsCreateSnapshotOpen(true)
                          }}
                        >
                          创建新快照
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => {
                          setIsOpenSnapshotOpen(true)
                        }}
                      >
                        切换快照
                      </button>
                      <button
                        type="button"
                        onClick={() => downloadSnapshot(snapshotExportState.data)}
                      >
                        <Download size={13} aria-hidden="true" /> 下载 JSON
                      </button>
                    </div>
                  </div>
                  <p className="graphs-snapshot-source__stats">
                    <strong>{snapshotExportState.data.nodes.length.toLocaleString('zh-CN')}</strong> 节点
                    <span aria-hidden="true"> · </span>
                    <strong>{snapshotExportState.data.edges.length.toLocaleString('zh-CN')}</strong> 关系
                    <span aria-hidden="true"> · </span>
                    <strong>{snapshotExportState.data.stats.field_count.toLocaleString('zh-CN')}</strong> 个领域
                  </p>
                  {isMockPreview && (
                    <small className="graphs-mock-boundary">
                      本地 Mock 的扩充岗位只用于布局与筛选验证，不代表真实服务或数据库结果。
                    </small>
                  )}
                </div>
              )}
          </div>
        )}

        <div
          id="graphs-split-panel"
          className="graphs-split__panel"
          aria-label="能力图谱页面内容"
        >
          <ResourcePageHeader
            icon={Network}
            headingId="graphs-heading"
            eyebrow="Knowledge projection"
            title="能力图谱"
          />

          <div className={`rw-graph-studio rw-graph-studio--${isSnapshotView ? 'snapshots' : 'explore'}`}>
            {!isSnapshotView ? (
              <main className="rw-graph-studio__canvas">
                <GraphExplorer
                  key={graphJobId ? `job:${graphJobId}` : `field:${graphField ?? ''}`}
                  graphField={graphField}
                  graphJobId={graphJobId}
                  onOpenOverview={onOpenOverview}
                  onOpenField={onOpenField}
                  onOpenJob={onOpenJob}
                  onManualQuery={handleAdvancedGraphQuery}
                />
              </main>
            ) : (
              <main className="rw-graph-studio__canvas">
                {snapshotExportState.status === 'loading' && (
                  <ResourceFeedback tone="loading">正在读取全景快照……</ResourceFeedback>
                )}
                {snapshotExportState.status === 'success' && (
                  <section
                    ref={snapshotOverviewRef}
                    className="graphs-snapshot-summary"
                    aria-label="快照全景"
                    tabIndex={-1}
                  >
                    <SnapshotCompositionOverview
                      snapshot={snapshotExportState.data}
                      onOpenField={onOpenField}
                    />
                  </section>
                )}
                {snapshotExportState.status === 'idle' && (
                  <ResourceEmpty
                    title="全景视图需要一次图谱快照。"
                    description="后端没有实时全景接口。创建快照后，才能查看整个工作区在某一时刻冻结的图谱。"
                    action={(
                      <div className="graphs-dialog-actions">
                        {canRebuild ? (
                          <button
                            type="button"
                            className="is-primary"
                            onClick={() => setIsCreateSnapshotOpen(true)}
                          >
                            创建快照
                          </button>
                        ) : (
                          <button type="button" onClick={() => setIsOpenSnapshotOpen(true)}>
                            打开已有快照
                          </button>
                        )}
                        <button type="button" onClick={openJobDirect}>
                          <Search size={13} aria-hidden="true" /> 岗位直达
                        </button>
                      </div>
                    )}
                  />
                )}
                {snapshotExportState.status === 'error'
                  && !isOpenSnapshotOpen && (
                  <ResourceFeedback
                    tone="error"
                    title="快照读取失败"
                    action={(
                      <div className="graphs-dialog-actions">
                        <button type="button" onClick={() => setIsOpenSnapshotOpen(true)}>
                          切换快照
                        </button>
                        <button type="button" onClick={openJobDirect}>
                          <Search size={13} aria-hidden="true" /> 岗位直达
                        </button>
                      </div>
                    )}
                  >
                    {snapshotExportState.message}
                  </ResourceFeedback>
                )}
              </main>
            )}
          </div>
        </div>

        {isSnapshotView
          && isGraphViewerOpen
          && snapshotExportState.status === 'success'
          && isGraphPanelVisible && (
          <button
            type="button"
            className="graphs-split__resizer"
            role="separator"
            aria-label="调整图谱页面栏宽度"
            aria-orientation="vertical"
            aria-valuemin={graphPanelMinWidth}
            aria-valuemax={graphPanelAriaMaxWidth}
            aria-valuenow={graphPanelWidth}
            title="拖动调整页面栏宽度"
            onPointerDown={(event) => {
              event.preventDefault()
              setIsResizingGraphPanel(true)
            }}
            onKeyDown={(event) => {
              if (event.key === 'ArrowLeft') {
                event.preventDefault()
                adjustGraphPanelWidth(-32)
              } else if (event.key === 'ArrowRight') {
                event.preventDefault()
                adjustGraphPanelWidth(32)
              } else if (event.key === 'Home') {
                event.preventDefault()
                setGraphPanelWidthWithinBounds(graphPanelMinWidth)
              } else if (event.key === 'End') {
                event.preventDefault()
                setGraphPanelWidthWithinBounds(getGraphPanelCollapsedMaxWidth())
              }
            }}
          >
            <GripVertical size={14} aria-hidden="true" />
          </button>
        )}

        {isSnapshotView
          && isGraphViewerOpen
          && snapshotExportState.status === 'success'
          && !isCanvasCollapsed && (
          <main
            id="graphs-split-canvas"
            className="graphs-split__canvas graphs-immersive-canvas"
            aria-label="星云图谱"
          >
            <header className="graphs-split__canvas-bar graphs-immersive-canvas__bar">
              <nav
                className="graphs-split__canvas-identity graphs-immersive-canvas__breadcrumb"
                aria-label="图谱查看路径"
              >
                <button
                  type="button"
                  onClick={closeGraphViewer}
                  title="返回能力图谱概览"
                >
                  能力图谱
                </button>
                <span aria-hidden="true">›</span>
                <h2 ref={graphViewerTitleRef} tabIndex={-1}>星云图谱</h2>
              </nav>
              <div className="graphs-split__canvas-actions graphs-immersive-canvas__actions">
                <div className="graphs-immersive-canvas__panel-actions">
                  <button
                    type="button"
                    className="graphs-split__icon-button"
                    onClick={() => setIsGraphPanelVisible((visible) => !visible)}
                    aria-controls="graphs-split-panel"
                    aria-label={isGraphPanelVisible ? '隐藏图谱页面栏' : '显示图谱页面栏'}
                    title={`${isGraphPanelVisible ? '隐藏' : '显示'}图谱页面栏（Ctrl+Alt+B）`}
                  >
                    {isGraphPanelVisible
                      ? <PanelLeftClose size={15} aria-hidden="true" />
                      : <PanelLeftOpen size={15} aria-hidden="true" />}
                  </button>
                  <button
                    type="button"
                    className="graphs-split__icon-button"
                    onClick={toggleGraphCanvasVisibility}
                    aria-controls="graphs-split-canvas"
                    aria-label={isCanvasCollapsed ? '显示图谱栏' : '隐藏图谱栏'}
                    title="显示/隐藏图谱栏（Ctrl+Alt+G）"
                  >
                    <PanelRightClose size={15} aria-hidden="true" />
                  </button>
                </div>
                <span className="graphs-immersive-canvas__action-separator" aria-hidden="true" />
                <button
                  type="button"
                  className="graphs-immersive-canvas__close"
                  onClick={closeGraphViewer}
                  title="返回能力图谱概览（Esc）"
                >
                  <X size={15} aria-hidden="true" /> 关闭图谱
                </button>
              </div>
            </header>
            <div className="graphs-split__canvas-body graphs-immersive-canvas__body">
              <GraphCanvas
                key={`${snapshotExportState.data.snapshot_id}:${snapshotExportState.data.created_at}:${snapshotExportState.data.nodes.length}:${snapshotExportState.data.edges.length}`}
                snapshot={snapshotExportState.data}
                allowDisclosureModeSwitch
                allowColorModeSwitch
                immersiveHint="按 Esc 关闭图谱。"
                onDrillDownNode={(node) => {
                  const identifier = getRecordIdentifier(node.properties)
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
                }}
              />
            </div>
          </main>
        )}

        {isSnapshotView
          && isGraphViewerOpen
          && snapshotExportState.status === 'success'
          && isCanvasCollapsed && (
          <button
            type="button"
            className="graphs-split__canvas-toggle"
            onClick={toggleGraphCanvasVisibility}
            aria-controls="graphs-split-canvas"
            aria-label="显示图谱栏"
            title="显示/隐藏图谱栏（Ctrl+Alt+G）"
          >
            <PanelRightOpen size={15} aria-hidden="true" /> 显示图谱
          </button>
        )}
      </div>

      <GraphsDialog
        open={isQueryResultOpen && queryState.status === 'success'}
        className="graphs-query-dialog"
        labelledBy="graphs-query-dialog-title"
        onRequestClose={() => setIsQueryResultOpen(false)}
      >
        {queryState.status === 'success' && (
          <article className="graphs-query-dialog__body">
            <header>
              <div>
                <p>{queryState.result.kind === 'job' ? '岗位图谱' : '领域图谱'}</p>
                <h3 id="graphs-query-dialog-title">{queryState.identifier}</h3>
              </div>
              <button
                type="button"
                aria-label="关闭查询结果"
                onClick={() => setIsQueryResultOpen(false)}
              >
                <X size={16} aria-hidden="true" />
              </button>
            </header>
            {queryState.result.kind === 'job'
              ? <JobGraphResult data={queryState.result.data} />
              : <FieldGraphResult data={queryState.result.data} />}
          </article>
        )}
      </GraphsDialog>

      <GraphsDialog
        open={isJobDirectOpen}
        className="graphs-action-dialog graphs-job-direct-dialog"
        labelledBy="graphs-job-direct-title"
        describedBy="graphs-job-direct-description"
        initialFocusRef={jobDirectInputRef}
        onRequestClose={closeJobDirect}
      >
        <article className="graphs-action-dialog__body">
          <header>
            <div>
              <h2 id="graphs-job-direct-title">岗位直达</h2>
              <p id="graphs-job-direct-description">
                搜索岗位名称后选择结果，或用已知岗位 ID 直接打开实时切片。
              </p>
            </div>
            <button type="button" aria-label="关闭岗位直达" onClick={closeJobDirect}>
              <X size={17} aria-hidden="true" />
            </button>
          </header>

          <form className="graphs-job-direct-form" onSubmit={handleJobDirectSearch}>
            <label>
              <span>岗位名称或 ID</span>
              <input
                ref={jobDirectInputRef}
                value={jobDirectQuery}
                placeholder="例如 机审策略 或 job_..."
                onChange={(event) => {
                  setJobDirectQuery(event.target.value)
                  if (jobDirectState.status === 'error') {
                    setJobDirectState({ status: 'idle' })
                  }
                }}
              />
            </label>
            <div className="graphs-dialog-actions">
              <button
                type="submit"
                className="is-primary"
                disabled={jobDirectState.status === 'loading'}
              >
                <Search size={14} aria-hidden="true" />
                {jobDirectState.status === 'loading' ? '搜索中…' : '搜索名称'}
              </button>
              <button type="button" onClick={() => navigateToJob(jobDirectQuery)}>
                按 ID 打开
              </button>
            </div>
          </form>

          {jobDirectState.status === 'loading' && (
            <ResourceFeedback tone="loading">正在搜索岗位……</ResourceFeedback>
          )}
          {jobDirectState.status === 'error' && (
            <ResourceFeedback tone="error" title="岗位直达失败">
              {jobDirectState.message}
            </ResourceFeedback>
          )}
          {jobDirectState.status === 'success' && jobDirectState.items.length === 0 && (
            <ResourceEmpty
              headingLevel={3}
              title="没有匹配岗位"
              description="调整名称关键词，或使用准确岗位 ID 直接打开。"
            />
          )}
          {jobDirectState.status === 'success' && jobDirectState.items.length > 0 && (
            <ul className="graphs-job-direct-results" aria-label="岗位搜索结果">
              {jobDirectState.items.map((job) => (
                <li key={job.job_id}>
                  <button type="button" onClick={() => navigateToJob(job.job_id)}>
                    <strong>{job.job_name || job.normalized_name || job.job_id}</strong>
                    <span>{job.field} · {job.level}</span>
                    <code>{job.job_id}</code>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </article>
      </GraphsDialog>

      <GraphsDialog
        open={isCreateSnapshotOpen}
        className="graphs-action-dialog"
        labelledBy="graphs-create-dialog-title"
        describedBy="graphs-create-dialog-description"
        initialFocusRef={createSnapshotInputRef}
        onRequestClose={() => {
          setIsCreateSnapshotOpen(false)
          setPendingSnapshot(null)
        }}
      >
        <article className="graphs-action-dialog__body">
          <header>
            <div>
              <h2 id="graphs-create-dialog-title">创建图谱快照</h2>
              <p id="graphs-create-dialog-description">
                保存当前业务图谱投影，供后续查看与导出。
              </p>
            </div>
            <button
              type="button"
              aria-label="关闭创建快照"
              onClick={() => setIsCreateSnapshotOpen(false)}
            >
              <X size={17} aria-hidden="true" />
            </button>
          </header>

          <form className="graphs-snapshot-form" onSubmit={handleSnapshotSubmit}>
            <label>
              <span>快照标签</span>
              <input
                ref={createSnapshotInputRef}
                value={snapshotLabel}
                maxLength={200}
                placeholder="可选，便于识别用途"
                onChange={(event) => setSnapshotLabel(event.target.value)}
              />
            </label>
            <label className="graphs-snapshot-form__check">
              <input
                type="checkbox"
                checked={rebuildBeforeSnapshot}
                onChange={(event) => {
                  setRebuildBeforeSnapshot(event.target.checked)
                  setPendingSnapshot(null)
                }}
              />
              <span>
                <strong>创建前重建业务图谱</strong>
                <small>会从 PostgreSQL 重建 Neo4j 投影。</small>
              </span>
            </label>

            {snapshotBuildState.status === 'error' && (
              <p className="graphs-dialog-error" role="alert">
                {snapshotBuildState.message}
              </p>
            )}

            {pendingSnapshot && (
              <div className="graphs-rebuild-confirmation" role="alert">
                <strong>确认先重建再创建？</strong>
                <p>这会替换 Neo4j 中的业务图谱投影。</p>
                <div>
                  <button type="button" onClick={() => void runSnapshotBuild(pendingSnapshot)}>
                    确认重建
                  </button>
                  <button type="button" onClick={() => setPendingSnapshot(null)}>取消</button>
                </div>
              </div>
            )}

            <footer className="graphs-dialog-actions">
              <button type="button" onClick={() => setIsCreateSnapshotOpen(false)}>取消</button>
              <button
                type="submit"
                className="is-primary"
                disabled={snapshotBuildState.status === 'loading'}
              >
                <Archive size={14} aria-hidden="true" />
                {snapshotBuildState.status === 'loading' ? '创建中…' : '创建快照'}
              </button>
            </footer>
          </form>
        </article>
      </GraphsDialog>

      <GraphsDialog
        open={isOpenSnapshotOpen}
        className="graphs-action-dialog graphs-action-dialog--open"
        labelledBy="graphs-open-dialog-title"
        describedBy="graphs-open-dialog-description"
        initialFocusRef={openSnapshotInputRef}
        onRequestClose={() => setIsOpenSnapshotOpen(false)}
      >
        <article className="graphs-action-dialog__body">
          <header>
            <div>
              <h2 id="graphs-open-dialog-title">切换图谱快照</h2>
              <p id="graphs-open-dialog-description">
                输入创建接口返回的快照 ID，切换全景的数据来源。
              </p>
            </div>
            <button
              type="button"
              aria-label="关闭切换快照"
              onClick={() => setIsOpenSnapshotOpen(false)}
            >
              <X size={17} aria-hidden="true" />
            </button>
          </header>

          <form className="graphs-snapshot-form" onSubmit={handleSnapshotExportSubmit}>
            <label>
              <span>快照 ID</span>
              <input
                ref={openSnapshotInputRef}
                value={snapshotIdInput}
                placeholder="例如 snapshot_..."
                onChange={(event) => setSnapshotIdInput(event.target.value)}
              />
            </label>
            <p className="graphs-snapshot-form__help">
              后端暂无快照列表接口，请保留创建时返回的 ID。
            </p>
            {snapshotExportState.status === 'error' && (
              <p className="graphs-dialog-error" role="alert">
                {snapshotExportState.message}
              </p>
            )}
            <footer className="graphs-dialog-actions">
              <button type="button" onClick={() => setIsOpenSnapshotOpen(false)}>取消</button>
              <button
                type="submit"
                className="is-primary"
                disabled={snapshotExportState.status === 'loading'}
              >
                <FolderOpen size={14} aria-hidden="true" />
                {snapshotExportState.status === 'loading' ? '读取中…' : '打开快照'}
              </button>
            </footer>
          </form>
        </article>
      </GraphsDialog>

    </section>
  )
}
