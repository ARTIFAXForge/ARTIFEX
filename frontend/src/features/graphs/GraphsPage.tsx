import {
  useEffect,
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
  Maximize2,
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
  getSnapshotDownloadFileName,
  serializeSnapshotExport,
} from './graphRequests'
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
type GraphWorkspaceMode = 'explore' | 'snapshots'

const graphPanelMinWidth = 320
const graphPanelDefaultWidth = 360
const graphCanvasMinWidth = 360
const graphSplitDividerWidth = 10

const isMockPreview = import.meta.env.VITE_ARTIFEX_PREVIEW_MODE === 'mock'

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

function SnapshotStats({
  snapshot,
}: {
  snapshot: GraphSnapshotBuildResult
}) {
  return (
    <dl className="graph-snapshot-stats">
      <div>
        <dt>岗位</dt>
        <dd>{snapshot.job_count}</dd>
      </div>
      <div>
        <dt>技能</dt>
        <dd>{snapshot.skill_count}</dd>
      </div>
      <div>
        <dt>领域</dt>
        <dd>{snapshot.field_count}</dd>
      </div>
      <div>
        <dt>证据</dt>
        <dd>{snapshot.evidence_count}</dd>
      </div>
      <div>
        <dt>来源</dt>
        <dd>{snapshot.source_count}</dd>
      </div>
      <div>
        <dt>关系</dt>
        <dd>{snapshot.edge_count}</dd>
      </div>
    </dl>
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
}

export function GraphsPage({ canRebuild = true }: GraphsPageProps = {}) {
  const [workspaceMode, setWorkspaceMode] = useState<GraphWorkspaceMode>('explore')
  const [queryKind, setQueryKind] = useState<GraphQueryKind>('job')
  const [identifierInput, setIdentifierInput] = useState('')
  const [isQueryResultOpen, setIsQueryResultOpen] = useState(false)
  const [isCreateSnapshotOpen, setIsCreateSnapshotOpen] = useState(false)
  const [isOpenSnapshotOpen, setIsOpenSnapshotOpen] = useState(false)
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
  const [openViewerAfterSnapshotDialog, setOpenViewerAfterSnapshotDialog] =
    useState(false)
  const createSnapshotInputRef = useRef<HTMLInputElement>(null)
  const openSnapshotInputRef = useRef<HTMLInputElement>(null)
  const graphViewerTitleRef = useRef<HTMLHeadingElement>(null)
  const graphViewerReturnFocusRef = useRef<HTMLElement | null>(null)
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
  const graphControllerRef = useRef<AbortController | null>(null)
  const snapshotControllerRef = useRef<AbortController | null>(null)
  const exportControllerRef = useRef<AbortController | null>(null)

  useEffect(() => {
    return () => {
      graphControllerRef.current?.abort()
      snapshotControllerRef.current?.abort()
      exportControllerRef.current?.abort()
    }
  }, [])

  useEffect(() => {
    if (!isGraphViewerOpen) return

    const focusTarget = window.setTimeout(() => {
      graphViewerTitleRef.current?.focus()
    }, 0)

    function toggleGraphWorkspaceShortcut(event: KeyboardEvent) {
      const target = event.target
      const isEditingText = target instanceof HTMLElement
        && Boolean(target.closest('input, textarea, select, [contenteditable="true"]'))

      if (isEditingText) return

      if (event.ctrlKey && event.altKey && event.key.toLowerCase() === 'b') {
        event.preventDefault()
        setIsGraphPanelVisible((visible) => !visible)
      } else if (event.ctrlKey && event.altKey && event.key.toLowerCase() === 'g') {
        event.preventDefault()
        setIsCanvasCollapsed((collapsed) => !collapsed)
      }
    }

    window.addEventListener('keydown', toggleGraphWorkspaceShortcut)
    return () => {
      window.clearTimeout(focusTarget)
      window.removeEventListener('keydown', toggleGraphWorkspaceShortcut)
    }
  }, [isGraphViewerOpen])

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
  }, [graphPanelWidth, isCanvasCollapsed, isGraphViewerOpen])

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

  function openGraphViewer() {
    graphViewerReturnFocusRef.current = document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null
    setIsGraphPanelVisible(true)
    setIsCanvasCollapsed(false)
    setIsGraphViewerOpen(true)
  }

  function closeGraphViewer() {
    setIsGraphViewerOpen(false)
    setIsCanvasCollapsed(false)
    setIsResizingGraphPanel(false)
    const returnTarget = graphViewerReturnFocusRef.current
    graphViewerReturnFocusRef.current = null
    if (returnTarget?.isConnected) {
      window.setTimeout(() => returnTarget.focus(), 0)
    }
  }

  async function handleGraphQuery(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault()
    const identifier = identifierInput.trim()

    if (!identifier) {
      setQueryState({
        status: 'error',
        message: queryKind === 'job' ? '请输入岗位 ID' : '请输入领域代码',
      })
      return
    }

    graphControllerRef.current?.abort()
    const controller = new AbortController()
    graphControllerRef.current = controller
    setQueryState({ status: 'loading' })

    try {
      const result =
        queryKind === 'job'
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

  async function loadSnapshotExport(
    snapshotId: string,
    openViewer = false,
  ) {
    const normalizedSnapshotId = snapshotId.trim()

    if (!normalizedSnapshotId) {
      setSnapshotExportState({
        status: 'error',
        message: '请输入快照 ID',
      })
      return
    }

    exportControllerRef.current?.abort()
    const controller = new AbortController()
    exportControllerRef.current = controller
    setSnapshotExportState({ status: 'loading' })

    try {
      const data = await getGraphSnapshotExport(
        normalizedSnapshotId,
        controller.signal,
      )

      if (!controller.signal.aborted) {
        setSnapshotExportState({ status: 'success', data })
        if (openViewer) {
          if (isOpenSnapshotOpen) {
            setOpenViewerAfterSnapshotDialog(true)
            setIsOpenSnapshotOpen(false)
          } else {
            openGraphViewer()
          }
        }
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
    void loadSnapshotExport(snapshotIdInput, true)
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
        className={`graphs-split graphs-immersive-workspace${isGraphViewerOpen && snapshotExportState.status === 'success' ? ' is-canvas-open' : ''}${!isGraphPanelVisible ? ' is-panel-hidden' : ''}${isCanvasCollapsed ? ' is-canvas-collapsed' : ''}${isResizingGraphPanel ? ' is-resizing' : ''}`}
        style={{ '--graphs-panel-width': `${graphPanelWidth}px` } as CSSProperties}
        aria-label="能力图谱工作区"
        role="region"
      >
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

          <div className="graphs-mode-bar">
            <div className="rw-segmented" role="group" aria-label="图谱工作模式">
              <button
                type="button"
                aria-pressed={workspaceMode === 'explore'}
                className={workspaceMode === 'explore' ? 'is-active' : ''}
                onClick={() => setWorkspaceMode('explore')}
              >
                <Network size={14} aria-hidden="true" /> 探索
              </button>
              <button
                type="button"
                aria-pressed={workspaceMode === 'snapshots'}
                className={workspaceMode === 'snapshots' ? 'is-active' : ''}
                onClick={() => setWorkspaceMode('snapshots')}
              >
                <Archive size={14} aria-hidden="true" /> 快照
              </button>
            </div>

            {workspaceMode === 'snapshots' && (
              <div className="graphs-snapshot-actions" aria-label="快照操作">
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
                    <Archive size={14} aria-hidden="true" /> 创建快照
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    if (snapshotExportState.status === 'error') {
                      setSnapshotExportState({ status: 'idle' })
                    }
                    setIsOpenSnapshotOpen(true)
                  }}
                >
                  <FolderOpen size={14} aria-hidden="true" /> 打开快照
                </button>
              </div>
            )}

            <div className="graphs-runtime-boundary">
              <ResourceFeedback tone="notice" title="运行时事实边界">
                <span>查询与快照来自现有图谱接口；JSON 下载由浏览器生成。</span>
                {isMockPreview && (
                  <span className="graphs-mock-boundary">
                    本地 Mock 额外生成 108 个岗位，只用于百岗布局与筛选验证，不代表真实服务或数据库结果。
                  </span>
                )}
              </ResourceFeedback>
            </div>
          </div>

          <div className={`rw-graph-studio rw-graph-studio--${workspaceMode}`}>
        {workspaceMode === 'explore' && (
          <aside className="rw-graph-studio__controls" aria-label="图谱控制区">
            <section className="graphs-query-panel">
              <div className="graphs-section-heading">
                <div><p>关系查询</p><h3>定位图谱对象</h3></div>
              </div>
              <form className="graphs-query-form" onSubmit={handleGraphQuery}>
                <label>
                  <span>查询对象</span>
                  <select
                    value={queryKind}
                    onChange={(event) => {
                      setQueryKind(event.target.value as GraphQueryKind)
                      setQueryState({ status: 'idle' })
                    }}
                  >
                    <option value="job">岗位图谱</option>
                    <option value="field">领域图谱</option>
                  </select>
                </label>
                <label className="graphs-query-form__identifier">
                  <span>{queryKind === 'job' ? '岗位 ID' : '领域代码'}</span>
                  <input
                    value={identifierInput}
                    placeholder={queryKind === 'job' ? '例如 job_ai_engineer' : '例如 artificial_intelligence'}
                    onChange={(event) => setIdentifierInput(event.target.value)}
                  />
                </label>
                <button type="submit" disabled={queryState.status === 'loading'}>
                  <Search size={15} aria-hidden="true" /> {queryState.status === 'loading' ? '查询中…' : '查询图谱'}
                </button>
              </form>
            </section>
          </aside>
        )}

        <main className="rw-graph-studio__canvas">
          {workspaceMode === 'explore' ? (
            <>
              {queryState.status === 'idle' && (
                <ResourceEmpty title="输入一个真实标识开始探索" description="图谱尚未同步时，后端会返回明确的 404，而不是伪造空关系。" />
              )}
              {queryState.status === 'loading' && <ResourceFeedback tone="loading">正在读取图谱结构……</ResourceFeedback>}
              {queryState.status === 'error' && <ResourceFeedback tone="error" title="图谱查询失败">{queryState.message}</ResourceFeedback>}
              {queryState.status === 'success' && (
                <ResourceEmpty
                  title={`${queryState.result.kind === 'job' ? '岗位图谱' : '领域图谱'}已就绪`}
                  description={`${queryState.identifier} 的投影结果在查询面板中查看；关闭后可继续查询其他标识。`}
                  action={(
                    <button
                      type="button"
                      className="graphs-result-reopen"
                      onClick={() => setIsQueryResultOpen(true)}
                    >
                      查看查询结果
                    </button>
                  )}
                />
              )}
            </>
          ) : (
            <>
              {snapshotExportState.status === 'success' && (
                <section className="graphs-snapshot-summary" aria-label="已打开的快照">
                  <header>
                    <div>
                      <span className="graphs-snapshot-summary__state">快照已读取</span>
                      <h3>{snapshotExportState.data.snapshot_id}</h3>
                      <p>
                        {snapshotExportState.data.label ?? '未设置标签'}
                        <span aria-hidden="true"> · </span>
                        {formatDateTime(snapshotExportState.data.created_at)}
                      </p>
                    </div>
                    <div className="graphs-snapshot-summary__actions">
                      <button
                        type="button"
                        className="is-primary"
                        onClick={openGraphViewer}
                      >
                        <Maximize2 size={14} aria-hidden="true" /> 打开图谱
                      </button>
                      <button type="button" onClick={() => downloadSnapshot(snapshotExportState.data)}>
                        <Download size={14} aria-hidden="true" /> 下载 JSON
                      </button>
                    </div>
                  </header>
                  <dl className="graphs-export-summary">
                    <div><dt>标签</dt><dd>{snapshotExportState.data.label ?? '未设置'}</dd></div>
                    <div><dt>节点</dt><dd>{snapshotExportState.data.nodes.length}</dd></div>
                    <div><dt>关系</dt><dd>{snapshotExportState.data.edges.length}</dd></div>
                    <div><dt>创建时间</dt><dd>{formatDateTime(snapshotExportState.data.created_at)}</dd></div>
                  </dl>
                </section>
              )}
              {snapshotExportState.status !== 'success'
                && snapshotBuildState.status === 'success' && (
                <section className="graphs-snapshot-summary" aria-label="新创建的快照">
                  <header>
                    <div>
                      <span className="graphs-snapshot-summary__state">快照已创建</span>
                      <h3>{snapshotBuildState.data.snapshot_id}</h3>
                      <p>
                        {formatDateTime(snapshotBuildState.data.created_at)}
                        <span aria-hidden="true"> · </span>
                        {snapshotBuildState.data.rebuild_performed ? '已执行重建' : '使用现有图谱'}
                      </p>
                    </div>
                    <div className="graphs-snapshot-summary__actions">
                      <button
                        type="button"
                        className="is-primary"
                        disabled={snapshotExportState.status === 'loading'}
                        onClick={() => void loadSnapshotExport(snapshotBuildState.data.snapshot_id, true)}
                      >
                        <Maximize2 size={14} aria-hidden="true" />
                        {snapshotExportState.status === 'loading' ? '读取中…' : '读取并打开'}
                      </button>
                    </div>
                  </header>
                  <SnapshotStats snapshot={snapshotBuildState.data} />
                </section>
              )}
              {snapshotBuildState.status !== 'success'
                && snapshotExportState.status !== 'success' && (
                <div className="graphs-snapshot-empty">
                  <Archive size={21} aria-hidden="true" />
                  <div>
                    <h2>从一个快照开始</h2>
                    <p>
                      创建当前投影的快照，或输入已有快照 ID。图谱会在主界面的三栏工作区中打开。
                    </p>
                    {!canRebuild && (
                      <small>当前角色没有知识重建权限，只能打开和导出已有快照。</small>
                    )}
                  </div>
                </div>
              )}
            </>
          )}
        </main>
        </div>
        </div>

        {isGraphViewerOpen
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

        {isGraphViewerOpen
          && snapshotExportState.status === 'success'
          && !isCanvasCollapsed && (
          <main
            id="graphs-split-canvas"
            className="graphs-split__canvas graphs-immersive-canvas"
            aria-label="星云图谱"
          >
            <header className="graphs-split__canvas-bar graphs-immersive-canvas__bar">
              <div className="graphs-split__canvas-identity graphs-immersive-canvas__identity">
                <span>能力图谱</span>
                <h2 ref={graphViewerTitleRef} tabIndex={-1}>星云图谱</h2>
              </div>
              <div className="graphs-split__canvas-actions graphs-immersive-canvas__actions">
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
                  onClick={() => setIsCanvasCollapsed((collapsed) => !collapsed)}
                  aria-controls="graphs-split-canvas"
                  aria-label={isCanvasCollapsed ? '显示图谱栏' : '隐藏图谱栏'}
                  title="显示/隐藏图谱栏（Ctrl+Alt+G）"
                >
                  <PanelRightClose size={15} aria-hidden="true" />
                </button>
                <button
                  type="button"
                  onClick={closeGraphViewer}
                >
                  <X size={15} aria-hidden="true" /> 关闭图谱
                </button>
              </div>
            </header>
            <div className="graphs-split__canvas-body graphs-immersive-canvas__body">
              <GraphCanvas
                key={`${snapshotExportState.data.snapshot_id}:${snapshotExportState.data.created_at}:${snapshotExportState.data.nodes.length}:${snapshotExportState.data.edges.length}`}
                snapshot={snapshotExportState.data}
              />
            </div>
          </main>
        )}

        {isGraphViewerOpen
          && snapshotExportState.status === 'success'
          && isCanvasCollapsed && (
          <button
            type="button"
            className="graphs-split__canvas-toggle"
            onClick={() => setIsCanvasCollapsed(false)}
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
        onAfterClose={() => {
          if (!openViewerAfterSnapshotDialog) return
          setOpenViewerAfterSnapshotDialog(false)
          openGraphViewer()
        }}
      >
        <article className="graphs-action-dialog__body">
          <header>
            <div>
              <h2 id="graphs-open-dialog-title">打开图谱快照</h2>
              <p id="graphs-open-dialog-description">
                输入创建接口返回的快照 ID，读取后直接进入图谱视窗。
              </p>
            </div>
            <button
              type="button"
              aria-label="关闭打开快照"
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
                {snapshotExportState.status === 'loading' ? '读取中…' : '读取并打开'}
              </button>
            </footer>
          </form>
        </article>
      </GraphsDialog>

    </section>
  )
}
